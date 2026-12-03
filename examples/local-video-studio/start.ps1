param([string]$StudioRoot='D:\video-studio',[string]$SuperClawData='D:\SuperClaw\data',[string]$Workspace='D:\SuperClaw\projects')
$ErrorActionPreference='Stop'
$env:VIDEO_STUDIO_ROOT=$StudioRoot
$env:SUPERCLAW_DATA=$SuperClawData
$env:SUPERCLAW_WORKSPACE=$Workspace
$env:HF_HOME=Join-Path $StudioRoot 'cache\huggingface'
$env:TORCH_HOME=Join-Path $StudioRoot 'cache\torch'
$env:TEMP=Join-Path $StudioRoot 'temp'
$env:TMP=$env:TEMP
$env:N8N_USER_FOLDER=Join-Path $StudioRoot 'n8n-data'
$env:N8N_LISTEN_ADDRESS='127.0.0.1'
$env:N8N_HOST='localhost'
$env:N8N_PORT='5678'
$env:N8N_PROTOCOL='http'
$env:N8N_DIAGNOSTICS_ENABLED='false'
$env:N8N_VERSION_NOTIFICATIONS_ENABLED='false'
function Test-LocalPort([int]$Port){
 $client=[Net.Sockets.TcpClient]::new()
 try{$client.Connect('127.0.0.1',$Port);return $true}catch [Net.Sockets.SocketException]{return $false}finally{$client.Dispose()}
}
if(!(Test-Path -LiteralPath (Join-Path $StudioRoot 'private\worker-token.txt'))){throw 'Run setup.ps1 first.'}
if(!(Test-LocalPort 5678)){
 $entry=Join-Path $StudioRoot 'n8n\node_modules\n8n\bin\n8n'
 Start-Process -FilePath (Get-Command node.exe).Source -ArgumentList "`"$entry`" start" -WorkingDirectory (Join-Path $StudioRoot 'n8n') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $StudioRoot 'logs\n8n.log') -RedirectStandardError (Join-Path $StudioRoot 'logs\n8n-error.log')
}
if(!(Test-LocalPort 8190)){
 $entry=Join-Path $StudioRoot 'worker.py'
 Start-Process -FilePath (Join-Path $StudioRoot 'venv\Scripts\python.exe') -ArgumentList "`"$entry`"" -WorkingDirectory $StudioRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $StudioRoot 'logs\worker.log') -RedirectStandardError (Join-Path $StudioRoot 'logs\worker-error.log')
}
