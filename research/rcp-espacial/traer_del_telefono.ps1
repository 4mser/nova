# Copia por cable (MTP) los ultimos videos o fotos de DCIM\Camera del telefono a una carpeta del PC.
#   powershell -File traer_del_telefono.ps1 -Destino C:\ruta -Tipo video -Cantidad 1 [-DespuesDe 20261121_200000]
# Imprime la ruta de cada archivo copiado. El telefono tiene que estar desbloqueado y en "Transferir archivos".
param(
    [Parameter(Mandatory = $true)][string]$Destino,
    [ValidateSet('video', 'foto')][string]$Tipo = 'video',
    [int]$Cantidad = 1,
    [string]$DespuesDe = ''
)
$ErrorActionPreference = 'Stop'
$ext = if ($Tipo -eq 'video') { @('.mp4', '.mov') } else { @('.jpg', '.jpeg', '.heic') }
$sh = New-Object -ComObject Shell.Application
$camara = $null
foreach ($disp in $sh.NameSpace(17).Items()) {
    try { $alms = @($disp.GetFolder.Items()) } catch { continue }
    foreach ($alm in $alms) {
        try {
            $dcim = $alm.GetFolder.Items() | Where-Object { $_.Name -eq 'DCIM' } | Select-Object -First 1
            if ($dcim) { $camara = $dcim.GetFolder.Items() | Where-Object { $_.Name -eq 'Camera' } | Select-Object -First 1 }
        } catch { }
        if ($camara) { break }
    }
    if ($camara) { break }
}
if (-not $camara) { Write-Error 'No veo DCIM\Camera: desbloquea el telefono y elige Transferir archivos en la notificacion USB.' }
$items = @($camara.GetFolder.Items()) | Where-Object {
    $e = [string]$_.ExtendedProperty('System.FileExtension')
    ($ext -contains $e.ToLower()) -and ($DespuesDe -eq '' -or $_.Name -gt $DespuesDe)
} | Sort-Object Name | Select-Object -Last $Cantidad
if (-not $items) { Write-Error "No hay ${Tipo}s nuevos en el telefono." }
New-Item -ItemType Directory -Force -Path $Destino | Out-Null
$dest = $sh.NameSpace((Resolve-Path $Destino).Path)
foreach ($it in $items) {
    $nombre = $it.Name + [string]$it.ExtendedProperty('System.FileExtension')
    $tam = [int64]$it.ExtendedProperty('System.Size')
    $ruta = Join-Path (Resolve-Path $Destino).Path $nombre
    $dest.CopyHere($it, 4 + 16)
    $t0 = Get-Date
    while (-not (Test-Path $ruta) -or (Get-Item $ruta).Length -lt $tam) {
        if (((Get-Date) - $t0).TotalSeconds -gt 600) { Write-Error "La copia de $nombre no termino en 10 min" }
        Start-Sleep -Milliseconds 500
    }
    $ruta
}
