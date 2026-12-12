# Measure the spoken script offline. This helper is for Windows test machines only.
param(
    [Parameter(Mandatory=$true)][string[]]$Folders,
    [ValidateRange(-10,10)][int]$Rate=0,
    [string]$Language='804'
)
$ErrorActionPreference = 'Stop'
$speaker = New-Object -ComObject SAPI.SpVoice
$voices = $speaker.GetVoices("Language=$Language")
if ($voices.Count -lt 1) { throw 'No installed SAPI voice for the requested language.' }
$speaker.Voice = $voices.Item(0)
$speaker.Rate = $Rate
foreach ($folder in $Folders) {
    $dir = (Resolve-Path -LiteralPath $folder).Path
    $script = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $dir 'rehearsal.json') | ConvertFrom-Json
    $audio = Join-Path $dir 'speech'
    if (Test-Path -LiteralPath $audio) { throw 'Use a fresh measurement folder.' }
    New-Item -Path $audio -ItemType Directory | Out-Null
    $readings = foreach ($page in $script.pages) {
        $n = [int]$page.slide
        $file = Join-Path $audio "slide-$n.wav"
        $stream = New-Object -ComObject SAPI.SpFileStream
        $stream.Format.Type = 22
        $stream.Open($file, 3, $false)
        try {
            $speaker.AudioOutputStream = $stream
            [void]$speaker.Speak($page.spoken,16)
        } finally { $stream.Close() }
        $reader = [System.IO.BinaryReader]::new([System.IO.File]::OpenRead($file))
        try {
            $reader.BaseStream.Position = 12
            $bytesPerSecond = 0
            $dataBytes = 0
            while ($reader.BaseStream.Position + 8 -le $reader.BaseStream.Length) {
                $tag = [System.Text.Encoding]::ASCII.GetString($reader.ReadBytes(4))
                $length = $reader.ReadUInt32()
                $next = $reader.BaseStream.Position + $length + ($length % 2)
                if ($tag -eq 'fmt ') {
                    $reader.BaseStream.Position += 8
                    $bytesPerSecond = $reader.ReadUInt32()
                }
                if ($tag -eq 'data') { $dataBytes = $length }
                $reader.BaseStream.Position = $next
            }
            if (!$bytesPerSecond -or !$dataBytes) { throw 'Empty speech output.' }
            [pscustomobject]@{slide=$n; speech_seconds=[math]::Round($dataBytes/$bytesPerSecond,3)}
        } finally { $reader.Close() }
    }
    $result = [ordered]@{voice=$speaker.Voice.GetDescription(); rate=$Rate; deck_sha256=$script.deck_sha256; pages=@($readings)}
    $result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $dir 'measured.json') -Encoding UTF8
    Write-Output $dir
    $readings | Format-Table
}
