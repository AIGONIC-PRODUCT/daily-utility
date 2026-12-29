param(
  [string]$Container = "daily_utility_web-db-1",
  [string]$Database = "wrkconnect",
  [string]$User = "worker_connect",
  [string]$OutputDir = ".\backups\postgres",
  [int]$KeepDays = 14
)

$ErrorActionPreference = "Stop"

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupFile = Join-Path $OutputDir "${Database}_${timestamp}.sql"
$checksumFile = "${backupFile}.sha256"

Write-Host "Creating logical backup of '$Database' from container '$Container'..."
cmd /c "docker exec $Container pg_dump -U $User -d $Database --no-owner --no-acl > `"$backupFile`""
if ($LASTEXITCODE -ne 0) {
  throw "pg_dump failed with exit code $LASTEXITCODE"
}

$size = (Get-Item $backupFile).Length
if ($size -le 0) {
  Remove-Item $backupFile -Force -ErrorAction SilentlyContinue
  throw "Backup file is empty; aborting."
}

$hash = (Get-FileHash -Path $backupFile -Algorithm SHA256).Hash.ToLower()
"$hash  $(Split-Path $backupFile -Leaf)" | Set-Content -Path $checksumFile -Encoding ascii

Write-Host "Backup complete: $backupFile ($size bytes)"
Write-Host "Checksum written: $checksumFile"

# Prune only old backup files inside $OutputDir (never touches database or Docker volumes).
$cutoff = (Get-Date).AddDays(-$KeepDays)
Get-ChildItem -Path $OutputDir -File -Filter "${Database}_*.sql*" |
  Where-Object { $_.LastWriteTime -lt $cutoff } |
  Remove-Item -Force
Write-Host "Retention cleanup complete (keep last $KeepDays days)."
