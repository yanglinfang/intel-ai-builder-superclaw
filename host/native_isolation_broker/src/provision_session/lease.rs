//! Bounded reuse of an approved plan, on the original authenticated connection only.
//! No reconnect, renewed deadline, caller-supplied paths, policy, identity repair or commands.
use super::*;

const LEASE_DURATION: Duration = Duration::from_secs(15 * 60);
const MAX_REPAIRS: usize = 32;

pub(super) fn serve(
    client: &ProvisionPipeClient,
    session: &mut ProvisionSession,
    owner: &str,
    path_set: &Value,
    acl_plan: &Value,
) -> io::Result<()> {
    serve_with(client, session, LEASE_DURATION, || {
        match provision(owner, path_set, acl_plan, |_| Ok(())) {
            Ok(observation) => Ok(ProvisionFrame::Applied {
                path_set_digest: normalized_digest(path_set)?,
                acl_plan_digest: normalized_digest(acl_plan)?,
                observation,
            }),
            Err(failure) => Ok(ProvisionFrame::Refused {
                reason: failure.reason(),
            }),
        }
    })
}

fn serve_with(
    client: &ProvisionPipeClient,
    session: &mut ProvisionSession,
    duration: Duration,
    mut repair: impl FnMut() -> io::Result<ProvisionFrame>,
) -> io::Result<()> {
    let Some(body) = client.receive(Instant::now() + FRAME_TIMEOUT)? else {
        return Ok(());
    };
    if session.open(&body, Direction::ToBroker)? != (ProvisionFrame::Retain {}) {
        return Err(ProvisionProtocolError::UnexpectedFrame.into());
    }
    let deadline = Instant::now() + duration;
    answer(client, session, ProvisionFrame::Retained {})?;
    for _ in 0..MAX_REPAIRS {
        let Some(body) = client.receive(deadline)? else {
            return Ok(());
        };
        if !accepts_repair(
            &session.open(&body, Direction::ToBroker)?,
            Instant::now(),
            deadline,
        ) {
            return Err(ProvisionProtocolError::UnexpectedFrame.into());
        }
        // All ownership, path, reparse-point, grant and shipped-policy checks run again.
        // A repair admitted before expiry may finish; the deadline never slides.
        let receipt = repair()?;
        let refused = matches!(receipt, ProvisionFrame::Refused { .. });
        answer(client, session, receipt)?;
        if refused {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "leased repair refused",
            ));
        }
    }
    Ok(())
}

fn accepts_repair(frame: &ProvisionFrame, now: Instant, deadline: Instant) -> bool {
    now < deadline && *frame == (ProvisionFrame::Repair {})
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_a_payload_free_repair_before_expiry_is_allowed() {
        let now = Instant::now();
        let deadline = now + LEASE_DURATION;
        assert!(accepts_repair(&ProvisionFrame::Repair {}, now, deadline));
        assert!(!accepts_repair(
            &ProvisionFrame::Repair {},
            deadline,
            deadline
        ));
        assert!(!accepts_repair(
            &ProvisionFrame::Repair {},
            deadline + Duration::from_secs(1),
            deadline
        ));
        for frame in [
            ProvisionFrame::Retain {},
            ProvisionFrame::Provision {
                path_set: serde_json::json!({}),
                acl_plan: serde_json::json!({}),
            },
            ProvisionFrame::WfpPlan {
                wfp_plan: serde_json::json!({}),
            },
        ] {
            assert!(!accepts_repair(&frame, now, deadline));
        }
    }
    #[test]
    fn repair_cannot_smuggle_a_new_plan() {
        assert!(
            serde_json::from_value::<ProvisionFrame>(serde_json::json!({
                "op": "repair", "acl_plan": {}
            }))
            .is_err()
        );
    }
}

#[cfg(test)]
mod pipe_tests {
    use super::*;
    use crate::provision_session::pipe::ProvisionPipeServer;
    use crate::sid_win32::current_process_sid;
    use std::sync::{
        Arc,
        atomic::{AtomicUsize, Ordering},
    };
    use std::thread;

    fn soon() -> Instant {
        Instant::now() + Duration::from_secs(5)
    }
    fn run_case(frames: Vec<ProvisionFrame>, limit: Duration, expect_failure: bool) -> usize {
        let owner = current_process_sid().unwrap();
        let pipe_id = random_hex(16).unwrap();
        let server = ProvisionPipeServer::create(&pipe_id, &owner).unwrap();
        let calls = Arc::new(AtomicUsize::new(0));
        let count = calls.clone();
        let peer_owner = owner.clone();
        let broker = thread::spawn(move || {
            let client = ProvisionPipeClient::connect(&pipe_id, soon())?;
            client.bind_server(&peer_owner)?;
            let mut session = ProvisionSession::new(vec![42; 32], &peer_owner);
            serve_with(&client, &mut session, limit, || {
                count.fetch_add(1, Ordering::SeqCst);
                Ok(ProvisionFrame::Applied {
                    path_set_digest: "0".repeat(64),
                    acl_plan_digest: "1".repeat(64),
                    observation: serde_json::json!({}),
                })
            })
        });
        server.await_client(soon()).unwrap();
        let mut session = ProvisionSession::new(vec![42; 32], &owner);
        let retain = session
            .seal(ProvisionFrame::Retain {}, random_hex(16).unwrap())
            .unwrap();
        server.send(&retain, soon()).unwrap();
        let body = server.receive(soon()).unwrap().unwrap();
        assert_eq!(
            session.open(&body, Direction::ToOwner).unwrap(),
            ProvisionFrame::Retained {}
        );
        for frame in frames {
            let body = session.seal(frame, random_hex(16).unwrap()).unwrap();
            server.send(&body, soon()).unwrap();
            if let Some(reply) = server.receive(soon()).unwrap() {
                assert!(matches!(
                    session.open(&reply, Direction::ToOwner).unwrap(),
                    ProvisionFrame::Applied { .. }
                ));
            }
        }
        if limit < Duration::from_secs(1) {
            // Leave the owner connected: the broker itself must enforce expiry.
            assert!(server.receive(soon()).unwrap().is_none());
        }
        drop(server);
        let result = broker.join().unwrap();
        assert_eq!(result.is_err(), expect_failure, "{result:?}");
        calls.load(Ordering::SeqCst)
    }

    #[test]
    fn repairs_share_one_pipe_and_disconnect_revokes() {
        assert_eq!(
            run_case(
                vec![ProvisionFrame::Repair {}; 2],
                Duration::from_secs(5),
                false
            ),
            2
        );
    }
    #[test]
    fn broker_expires_even_when_owner_stays_connected() {
        assert_eq!(run_case(vec![], Duration::from_millis(40), true), 0);
    }
    #[test]
    fn renewed_lease_is_refused_before_repair() {
        assert_eq!(
            run_case(
                vec![ProvisionFrame::Retain {}],
                Duration::from_secs(5),
                true
            ),
            0
        );
    }
    #[test]
    fn replacement_plan_is_refused_before_repair() {
        assert_eq!(
            run_case(
                vec![ProvisionFrame::Provision {
                    path_set: serde_json::json!({}),
                    acl_plan: serde_json::json!({}),
                }],
                Duration::from_secs(5),
                true
            ),
            0
        );
    }
    #[test]
    fn broker_stops_after_32_repairs() {
        assert_eq!(
            run_case(
                vec![ProvisionFrame::Repair {}; 32],
                Duration::from_secs(5),
                false
            ),
            32
        );
    }
}
