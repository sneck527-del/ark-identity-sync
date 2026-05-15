"""检查图片元信息"""
from pathlib import Path
import struct


def get_jpeg_size(f: Path):
    with open(f, 'rb') as fh:
        data = fh.read(4096)
    for i in range(len(data) - 9):
        if data[i:i+2] in (b'\xff\xc0', b'\xff\xc1', b'\xff\xc2'):
            h, w = struct.unpack('>HH', data[i+5:i+9])
            return w, h
    return None, None


def get_png_size(f: Path):
    with open(f, 'rb') as fh:
        data = fh.read(24)
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        w, h = struct.unpack('>II', data[16:24])
        return w, h
    return None, None


male = Path(r'D:\桌面\1\男模特.png')
female = Path(r'D:\桌面\1\女模特.png')
base = Path(r'E:\code\小红书主页连接高清图片提取\新建文件夹\主页作品\永强Yongqiang\图文作品')
template_dir = [d for d in base.iterdir() if d.is_dir() and '68c30131' in d.name]

print('=== 男模 ===')
w, h = get_png_size(male)
print(f'  {male.name}: {w}x{h}, {male.stat().st_size // 1024} KB')

print('=== 女模 ===')
w, h = get_png_size(female)
print(f'  {female.name}: {w}x{h}, {female.stat().st_size // 1024} KB')

if template_dir:
    td = template_dir[0]
    print(f'\n=== 模板: {td.name} ===')
    for f in sorted(td.glob('*.jpg')):
        w, h = get_jpeg_size(f)
        print(f'  {f.name}: {w}x{h}, {f.stat().st_size // 1024} KB')

    txts = list(td.glob('*.txt'))
    if txts:
        print(f'\n=== 文案 ===')
        print(txts[0].read_text(encoding='utf-8').strip())
