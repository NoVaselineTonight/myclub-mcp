# myclub-mcp: install on Windows with one line. Paste this into PowerShell:
#
#   irm https://raw.githubusercontent.com/NoVaselineTonight/myclub-mcp/main/install.ps1 | iex
#
# It downloads the newest release, unpacks it into a temporary folder and runs the install.cmd
# inside it. That installs into %LOCALAPPDATA%\myclub-mcp, asks for your myClub login and adds
# the server to Claude desktop. The temporary folder is removed afterwards.
#
# Everything runs inside one block so that nothing here changes the PowerShell window it is
# pasted into, and there is no "exit": that would close the window.
& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'  # the progress bar makes downloads many times slower

    # MYCLUB_MCP_ZIP: a release zip on this computer or another address, for trying a build out.
    $source = $env:MYCLUB_MCP_ZIP
    if (-not $source) {
        $source = 'https://github.com/NoVaselineTonight/myclub-mcp/releases/latest/download/myclub-mcp.zip'
    }

    $work = Join-Path ([IO.Path]::GetTempPath()) ('myclub-mcp-' + [guid]::NewGuid().ToString('N'))
    $hadNoPause = $env:MYCLUB_MCP_NO_PAUSE
    try {
        New-Item -ItemType Directory -Path $work | Out-Null
        $zip = Join-Path $work 'myclub-mcp.zip'
        if (Test-Path -LiteralPath $source) {
            Copy-Item -LiteralPath $source -Destination $zip
        }
        else {
            Write-Host 'Downloading myclub-mcp ...'
            # Windows PowerShell 5.1 does not offer TLS 1.2 by default on older systems; GitHub requires it.
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri $source -OutFile $zip -UseBasicParsing
        }
        Expand-Archive -LiteralPath $zip -DestinationPath $work -Force
        $installer = Get-ChildItem -LiteralPath $work -Recurse -Filter 'install.cmd' | Select-Object -First 1
        if (-not $installer) { throw 'the download does not contain install.cmd' }

        # install.cmd waits for a key at the end so that a double-clicked window stays open.
        # Here the window stays open anyway.
        $env:MYCLUB_MCP_NO_PAUSE = '1'
        $run = Start-Process -FilePath $installer.FullName -NoNewWindow -Wait -PassThru
        if ($run.ExitCode -ne 0) {
            Write-Host ''
            Write-Host 'The installation did not finish. To try again, paste the same line once more.'
        }
    }
    catch {
        Write-Host ''
        Write-Host "The installation could not be started: $($_.Exception.Message)"
        Write-Host 'Check the internet connection and paste the same line once more.'
    }
    finally {
        $env:MYCLUB_MCP_NO_PAUSE = $hadNoPause
        if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue }
    }
}
