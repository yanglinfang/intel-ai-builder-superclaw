param([string]$StudioRoot='D:\video-studio')
$ErrorActionPreference='Stop'
$target=[IO.Path]::GetFullPath($StudioRoot)
$checkout=[IO.Path]::GetFullPath($PSScriptRoot)
if(-not [IO.Path]::IsPathRooted($StudioRoot)){throw 'Choose an absolute runtime path outside the source checkout.'}
if($target.Equals($checkout,[StringComparison]::OrdinalIgnoreCase) -or $target.StartsWith($checkout+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)){throw 'Runtime data must be outside the source checkout.'}
foreach($port in @(8190,5678)){
 $client=[Net.Sockets.TcpClient]::new()
 try{$client.Connect('127.0.0.1',$port);throw "Stop the existing service on port $port before installing."}
 catch [Net.Sockets.SocketException]{} finally{$client.Dispose()}
}
foreach($folder in @('','private','logs','outputs','temp','cache','n8n','n8n-data')){
 New-Item -ItemType Directory -Force -Path (Join-Path $target $folder) | Out-Null
}
# Restrict both credentials and n8n's database/encryption key to this owner and SYSTEM.
$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
foreach($folder in @('private','n8n-data')){
 $path=Join-Path $target $folder
 & icacls.exe $path /inheritance:r /grant:r "*$($sid):(OI)(CI)F" '*S-1-5-18:(OI)(CI)F' | Out-Null
 if($LASTEXITCODE -ne 0){throw 'Could not restrict runtime credential directory permissions.'}
}
$token=Join-Path $target 'private\worker-token.txt'
if(!(Test-Path -LiteralPath $token)){
 $bytes=New-Object byte[] 32
 $rng=[Security.Cryptography.RandomNumberGenerator]::Create()
 try{$rng.GetBytes($bytes)}finally{$rng.Dispose()}
 [IO.File]::WriteAllText($token,[Convert]::ToBase64String($bytes))
}
foreach($file in @('worker.py','render.py','studio_config.py','download_wan22.py','models.json','workflows.json','requirements.txt','start.ps1','build_walkthrough.py')){
 Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination (Join-Path $target $file)
}
Write-Output "Source installed in $target. Complete dependencies and n8n credential setup in README.md."
