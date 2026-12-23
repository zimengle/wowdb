# 一键将 GoldveinSync 插件安装到魔兽无限服 (_forever_) AddOns 目录
param(
    [string]$WowRoot = "F:\World of Warcraft"
)
$src = Join-Path $PSScriptRoot "GoldveinSync"
$dst = Join-Path $WowRoot "_forever_\Interface\AddOns\GoldveinSync"
if (-not (Test-Path (Join-Path $WowRoot "_forever_\Interface\AddOns"))) {
    Write-Error "未找到魔兽无限服插件目录：$WowRoot\_forever_\Interface\AddOns ，请通过 -WowRoot 参数指定您的游戏目录。"
    exit 1
}
New-Item -ItemType Directory -Force -Path $dst | Out-Null
Copy-Item -Path (Join-Path $src "*") -Destination $dst -Force
Write-Host "已成功安装 GoldveinSync 插件到：$dst" -ForegroundColor Green
Write-Host "进入游戏后（或 /reload），输入 /gv 即可一键导出角色全量字符串！" -ForegroundColor Yellow
