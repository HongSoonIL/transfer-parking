"""앱 아이콘 생성: icon_background.svg + icon_foreground.svg → Android·iOS·스토어용 PNG.

실행: python app/branding/make_icons.py  (Pillow와 Chrome 필요. 경로가 다르면 CHROME 환경 변수)
SVG는 Android 적응형 아이콘 규격(108×108, 가운데 72가 보이는 영역)으로 그린다.
"""
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
RES = HERE.parent / 'android/app/src/main/res'
IOS = HERE.parent / 'ios/Runner/Assets.xcassets/AppIcon.appiconset'
CHROME = os.environ.get('CHROME', r'C:\Program Files\Google\Chrome\Application\chrome.exe')
FULL = '0 0 108 108'
CROP = '17 17 74 74'  # iOS·스토어: 가장자리 여백을 잘라 낸다


def render(names, view_box, px=1024):
    inner = ''.join(re.search(r'<svg[^>]*>(.*)</svg>', (HERE / n).read_text('utf-8'), re.S)[1] for n in names)
    html = (f'<style>body{{margin:0}}svg{{display:block;width:{px}px;height:{px}px}}</style>'
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view_box}">{inner}</svg>')
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        page, out = Path(d, 'i.html'), Path(d, 'i.png')
        page.write_text(html, 'utf-8')
        subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--hide-scrollbars',
                        '--default-background-color=00000000', f'--user-data-dir={Path(d, "p")}',
                        f'--window-size={px},{px}', f'--screenshot={out}', page.as_uri()],
                       check=True, capture_output=True, timeout=60)
        return Image.open(out).convert('RGBA')


def save(img, path, px):
    path.parent.mkdir(parents=True, exist_ok=True)
    img.resize((px, px), Image.LANCZOS).save(path, optimize=True)


def main():
    bg, fg = 'icon_background.svg', 'icon_foreground.svg'
    full = render([bg, fg], CROP).convert('RGB')  # App Store는 투명 채널을 받지 않는다
    back, front = render([bg], FULL).convert('RGB'), render([fg], FULL)

    save(full, HERE / 'store/app-store-1024.png', 1024)
    save(full, HERE / 'store/google-play-512.png', 512)
    for e in json.loads((IOS / 'Contents.json').read_text('utf-8'))['images']:
        save(full, IOS / e['filename'], round(float(e['size'].split('x')[0]) * int(e['scale'][0])))

    mask = Image.new('L', full.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 1023, 1023), 210, fill=255)
    legacy = full.convert('RGBA')
    legacy.putalpha(mask)
    for name, scale in {'mdpi': 1, 'hdpi': 1.5, 'xhdpi': 2, 'xxhdpi': 3, 'xxxhdpi': 4}.items():
        out = RES / f'mipmap-{name}'
        save(legacy, out / 'ic_launcher.png', int(48 * scale))  # Android 7 이하
        save(back, out / 'ic_launcher_background.png', int(108 * scale))
        save(front, out / 'ic_launcher_foreground.png', int(108 * scale))


if __name__ == '__main__':
    main()
