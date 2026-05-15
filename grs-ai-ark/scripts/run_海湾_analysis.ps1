# Run template analysis on 海湾 template set
$base = "E:\code\小红书主页连接高清图片提取\新建文件夹\主页作品\永强Yongqiang\图文作品"
$dir = Get-ChildItem $base -Directory | Where-Object { $_.Name -like "*68c30131*" } | Select-Object -First 1
$python = "$env:LOCALAPPDATA\Programs\Python312\python.exe"
$script = "C:\Users\Administrator\.claude\skills\grs-ai-ark\scripts\analyze_template.py"

$env:PYTHONIOENCODING = "utf-8"
Write-Output "Template dir: $($dir.FullName)"
& $python $script $dir.FullName --theme-id bay_wedding
