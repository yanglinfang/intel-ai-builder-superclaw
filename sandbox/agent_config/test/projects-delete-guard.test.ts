import { afterEach, beforeEach, expect, test } from "bun:test"
import { readFileSync } from "node:fs"
import guard from "../profiles/standard/plugins/01_projects_delete_guard"

const isBlocked = guard.isDestructiveProjectsCommand
let oldDirectory: string | undefined
let oldPath: string | undefined
beforeEach(() => {
  oldDirectory = process.env.OPENCODE_DIRECTORY
  oldPath = process.env.SUPERCLAW_PATH
  delete process.env.OPENCODE_DIRECTORY
  delete process.env.SUPERCLAW_PATH
})
afterEach(() => {
  if (oldDirectory === undefined) delete process.env.OPENCODE_DIRECTORY
  else process.env.OPENCODE_DIRECTORY = oldDirectory
  if (oldPath === undefined) delete process.env.SUPERCLAW_PATH
  else process.env.SUPERCLAW_PATH = oldPath
})

const nativeCases = [
  'rm -f /workspace/apple_answer.txt',
  'rm -f "D:/SuperClaw/projects/apple_answer.txt"',
  'rm -f apple_answer.txt',
  'cd D:/SuperClaw/projects && rm -f apple_answer.txt',
  'rm -rf D:/SuperClaw/projects',
  'rm -f "D:/SuperClaw/projects/apple_answer.txt" "D:/SuperClaw/projects/apple_answer_v2.txt"',
  String.raw`rm -f "d:\SUPERCLAW\PROJECTS\apple_answer.txt"`,
  String.raw`rm -rf D:\SuperClaw\projects`,
  'rm -f D:/scratch/other.txt apple_answer.txt',
  'cd subdir && rm -f apple_answer.txt',
  'cd D:/scratch && rm -f apple_answer.txt',
  'cd D:/missing; rm -f apple_answer.txt',
  'pushd "d:/SUPERCLAW/projects/subdir"; unlink apple_answer.txt',
  'cd D:/scratch && rm D:/SuperClaw/projects/apple_answer.txt',
  'ls D:/SuperClaw/projects | xargs rm',
  'truncate --size 0 apple_answer.txt',
  'sudo rm -f apple_answer.txt',
]
for (const command of nativeCases) {
  test(`native blocks: ${command}`, () => {
    process.env.OPENCODE_DIRECTORY = "D:/SuperClaw/projects"
    expect(isBlocked(command)).toBe(true)
  })
}
for (const command of [
  'cat D:/SuperClaw/projects/apple_answer.txt',
  'echo "rm -f D:/SuperClaw/projects/apple_answer.txt"',
  'rm -f D:/SuperClaw/projects-other/apple_answer.txt',
  'rm -f D:/scratch/apple_answer.txt',
  'truncate --size 10 apple_answer.txt',
]) {
  test(`native allows: ${command}`, () => {
    process.env.OPENCODE_DIRECTORY = "D:/SuperClaw/projects"
    expect(isBlocked(command)).toBe(false)
  })
}

test("SUPERCLAW_PATH follows the normalizer's precedence and escapes regex characters", () => {
  process.env.SUPERCLAW_PATH = String.raw` D:\My Projects (test)+\ `
  process.env.OPENCODE_DIRECTORY = "D:/other"
  expect(isBlocked('rm -f "d:/my projects (test)+/file.txt"')).toBe(true)
  expect(isBlocked('rm -f "D:/My Projects (test)+-other/file.txt"')).toBe(false)
})

test("drive root and trailing separators work", () => {
  process.env.OPENCODE_DIRECTORY = "D:/"
  expect(isBlocked('rm -f D:/file.txt')).toBe(true)
  process.env.OPENCODE_DIRECTORY = "D:\\SuperClaw\\projects\\"
  expect(isBlocked('rm -f d:/superclaw/projects/file.txt')).toBe(true)
})

test("container behavior is unchanged with an unset or container workspace", () => {
  const cases: [string, boolean][] = [
    ['rm -f /workspace/apple_answer.txt', true],
    ['rm -rf /config', true], ['rm -rf /data', true],
    ['rm -f ~/workspace/file.txt', true], ['rm -f $HOME/workspace/file.txt', true],
    ['cd /workspace && rm -f file.txt', true],
    ['ls /workspace | xargs rm', true],
    ['rm -f file.txt', false], ['rm -f D:/SuperClaw/projects/file.txt', false],
    ['rm -rf /database /tmp/dataX /workspace-other', false],
    ['cd /workspace; cd /tmp; rm -f file.txt', false],
    ['cd /workspace && rm -f /tmp/file.txt', false],
    ['echo "rm -rf /workspace"', false], ['cat /workspace/file.txt', false],
  ]
  for (const root of [undefined, "/workspace"]) {
    if (root) process.env.OPENCODE_DIRECTORY = root
    else delete process.env.OPENCODE_DIRECTORY
    for (const [command, blocked] of cases) expect(isBlocked(command)).toBe(blocked)
  }
})

test("native protection is applied by both runtime hooks without executing commands", async () => {
  process.env.OPENCODE_DIRECTORY = "D:/SuperClaw/projects"
  const hooks = await guard({ client: { app: { log: async () => {} } } } as any)
  const output = { status: "allow" }
  await hooks["permission.ask"]!({ metadata: { command: 'rm -f apple_answer.txt' } } as any, output as any)
  expect(output.status).toBe("ask")
  await expect(hooks["tool.execute.before"]!({ tool: "bash" } as any,
    { args: { command: 'rm -f D:/SuperClaw/projects/apple_answer.txt' } } as any)).rejects.toThrow("DENIED")
})

test("all profiles ship identical guards", () => {
  const read = (profile: string) => readFileSync(new URL(`../profiles/${profile}/plugins/01_projects_delete_guard.ts`, import.meta.url), "utf8")
  expect(read("lite")).toBe(read("standard"))
  expect(read("pro")).toBe(read("standard"))
})
