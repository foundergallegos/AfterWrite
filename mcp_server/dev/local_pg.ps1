[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("start", "stop")]
    [string]$Action
)

$ErrorActionPreference = "Stop"

$ClusterPath = Join-Path ([System.IO.Path]::GetTempPath()) "afterwrite-local-pg-5433"
$MarkerPath = Join-Path $ClusterPath ".afterwrite-local-pg"
$InitSqlPath = Join-Path $PSScriptRoot "init.sql"
$Port = 5433

function Get-PostgresTool {
    param([string]$Name)

    $tool = Get-Command "$Name.exe" -ErrorAction SilentlyContinue
    if (-not $tool) {
        throw "$Name.exe was not found on PATH. Install PostgreSQL or add its bin directory to PATH."
    }
    return $tool.Source
}

function Invoke-Psql {
    param([string[]]$Arguments)

    $output = & $script:Psql @Arguments 2>&1
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        $details = ($output | ForEach-Object { $_.ToString() }) -join [Environment]::NewLine
        throw "psql failed with exit code ${exitCode}: $details"
    }
    $output
}

switch ($Action) {
    "start" {
        if (Test-Path $ClusterPath) {
            throw "The cluster path already exists; refusing to overwrite it: $ClusterPath"
        }

        $script:PgCtl = Get-PostgresTool "pg_ctl"
        $script:Psql = Get-PostgresTool "psql"
        $initDb = Get-PostgresTool "initdb"
        if (-not (Test-Path $InitSqlPath -PathType Leaf)) {
            throw "Initialization SQL was not found: $InitSqlPath"
        }

        New-Item -ItemType Directory -Path $ClusterPath | Out-Null
        $clusterCreated = $true
        $serverStarted = $false
        $setupComplete = $false
        $passwordFile = Join-Path ([System.IO.Path]::GetTempPath()) ("afterwrite-pg-admin-{0}.txt" -f [guid]::NewGuid().ToString("N"))
        $previousPgPassword = $env:PGPASSWORD
        try {
            $randomBytes = New-Object byte[] 32
            $randomGenerator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
            try {
                $randomGenerator.GetBytes($randomBytes)
            }
            finally {
                $randomGenerator.Dispose()
            }
            $adminPassword = ([System.BitConverter]::ToString($randomBytes)).Replace("-", "").ToLowerInvariant()
            [System.IO.File]::WriteAllText($passwordFile, $adminPassword, [System.Text.Encoding]::ASCII)

            & $initDb -D $ClusterPath -U postgres "--pwfile=$passwordFile" --auth-local=trust --auth-host=scram-sha-256
            if ($LASTEXITCODE -ne 0) {
                throw "initdb failed with exit code $LASTEXITCODE."
            }
            [System.IO.File]::WriteAllText($MarkerPath, "Managed by local_pg.ps1")
            Remove-Item -LiteralPath $passwordFile -Force

            & $script:PgCtl -D $ClusterPath -l (Join-Path $ClusterPath "postgres.log") -o "-h 127.0.0.1 -p $Port" -w start
            if ($LASTEXITCODE -ne 0) {
                throw "pg_ctl start failed with exit code $LASTEXITCODE."
            }
            $serverStarted = $true

            $env:PGPASSWORD = $adminPassword
            Invoke-Psql @("-X", "-h", "127.0.0.1", "-p", "$Port", "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", "CREATE ROLE app LOGIN PASSWORD 'app_pw';") | Out-Null
            Invoke-Psql @("-X", "-h", "127.0.0.1", "-p", "$Port", "-U", "postgres", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", "CREATE DATABASE demo OWNER app;") | Out-Null
            Invoke-Psql @("-X", "-h", "127.0.0.1", "-p", "$Port", "-U", "postgres", "-d", "demo", "-v", "ON_ERROR_STOP=1", "-f", $InitSqlPath) | Out-Null
            Invoke-Psql @("-X", "-h", "127.0.0.1", "-p", "$Port", "-U", "postgres", "-d", "demo", "-v", "ON_ERROR_STOP=1", "-c", "ALTER TABLE public.customers OWNER TO app;") | Out-Null

            $setupComplete = $true
            Write-Output "app: postgresql://app:app_pw@127.0.0.1:$Port/demo"
            Write-Output "verifier: postgresql://verifier:verifier_pw@127.0.0.1:$Port/demo"
        }
        finally {
            if (Test-Path $passwordFile) {
                Remove-Item -LiteralPath $passwordFile -Force
            }
            if ($null -eq $previousPgPassword) {
                Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
            }
            else {
                $env:PGPASSWORD = $previousPgPassword
            }
            if (-not $setupComplete -and $clusterCreated) {
                if ($serverStarted) {
                    & $script:PgCtl -D $ClusterPath -m fast -w stop
                    if ($LASTEXITCODE -ne 0) {
                        throw "pg_ctl could not stop the incomplete cluster."
                    }
                }
                Remove-Item -LiteralPath $ClusterPath -Recurse -Force
            }
        }
    }
    "stop" {
        if (-not (Test-Path $ClusterPath -PathType Container)) {
            throw "No local PostgreSQL cluster was found at $ClusterPath."
        }
        if (-not (Test-Path $MarkerPath -PathType Leaf)) {
            throw "Refusing to stop or remove a cluster not created by local_pg.ps1: $ClusterPath"
        }

        $script:PgCtl = Get-PostgresTool "pg_ctl"
        $statusOutput = & $script:PgCtl -D $ClusterPath status 2>&1
        $statusCode = $LASTEXITCODE
        if ($statusCode -eq 0) {
            & $script:PgCtl -D $ClusterPath -m fast -w stop
            if ($LASTEXITCODE -ne 0) {
                throw "pg_ctl stop failed with exit code $LASTEXITCODE."
            }
        }
        elseif ($statusCode -ne 3) {
            $details = ($statusOutput | ForEach-Object { $_.ToString() }) -join [Environment]::NewLine
            throw "Could not determine cluster status (exit code ${statusCode}): $details"
        }

        Remove-Item -LiteralPath $ClusterPath -Recurse -Force
        Write-Output "Stopped and removed local PostgreSQL cluster."
    }
}
