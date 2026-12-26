# -*- coding: utf-8 -*-
"""배포 버전 도장을 찍는다.

사파리와 서비스 워커가 옛 파일을 붙잡고 있을 때 어느 버전이 돌고 있는지
눈으로 확인할 수 있어야 해서, 커밋 시각을 앱 안에 넣어 둔다.
서비스 워커 캐시 이름도 같이 갱신해 새 배포가 확실히 내려가게 한다.

    python tools/stamp_build.py
"""
import io
import re
import sys
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))


MODULES = ['app.js', 'plate.js', 'voice.js', 'store.js', 'sync.js', 'result.js', 'patrol-log.js', 'dupes.js', 'walk-order.js', 'yard-data.js', 'yard-old-data.js', 'build.js']
ASSETS = MODULES + ['app.css']

# 진입 안내 앱(guide/) — 순회 앱과 같은 이유로 주소에 버전을 붙여야 한다.
GUIDE_MODULES = ['ui.js', 'assign.js', 'session.js', 'source.js', 'yard12-data.js']
GUIDE_ASSETS = GUIDE_MODULES + ['guide.css']

# 특이사항 받아쓰기 앱(daywork/) — 같은 이유로 주소에 버전을 붙인다.
# 이 앱은 캐시와 서비스 워커를 따로 쓰므로 배포도 따로 할 수 있다:
#   python tools/stamp_build.py --only daywork
# 순찰 중에 일지 앱만 고쳐 올려도 순회앱이 새로 받지 않는다.
DAYWORK_MODULES = ['app.js', 'entry.js', 'roster.js', 'workdate.js', 'listen.js',
                   'store.js', 'sync.js', 'log.js', 'update.js', 'build.js']
DAYWORK_ASSETS = DAYWORK_MODULES + ['app.css']


def stamp_daywork_urls(tag, build):
    """daywork/ 쪽 주소에도 같은 도장을 찍는다.

    daywork/index.html 은 `./src/app.js` 로, 모듈끼리는 `./entry.js` 로,
    순회앱과 함께 쓰는 것은 `../../src/plate.js` 로 서로를 부른다.
    """
    paths = ['daywork/index.html'] + [f'daywork/src/{m}' for m in DAYWORK_MODULES]
    changed = 0

    for path in paths:
        try:
            text = io.open(path, encoding='utf-8').read()
        except FileNotFoundError:
            continue
        original = text
        for asset in DAYWORK_ASSETS:
            text = re.sub(
                r'((?:\./|\./src/)%s)(\?v=\d+)?' % re.escape(asset),
                lambda m: m.group(1) + '?v=' + tag,
                text,
            )
        for asset in ['plate.js', 'voice.js']:      # 순회앱과 함께 쓰는 것
            text = re.sub(
                r'((?:\.\./\.\./src/)%s)(\?v=\d+)?' % re.escape(asset),
                lambda m: m.group(1) + '?v=' + tag,
                text,
            )
        if text != original:
            io.open(path, 'w', encoding='utf-8').write(text)
            changed += 1

    # 앱 안에 보이는 버전과, 실행할 때마다 캐시를 건너뛰고 받아와 비교하는 파일
    with io.open('daywork/src/build.js', 'w', encoding='utf-8') as f:
        f.write('// 자동 생성 파일 — `python tools/stamp_build.py --only daywork` 로 갱신.\n')
        f.write(f"export const BUILD = '{build}';\n")
    with io.open('daywork/version.json', 'w', encoding='utf-8') as f:
        f.write('{"build": "%s"}\n' % build)

    sw = io.open('daywork/sw.js', encoding='utf-8').read()
    sw = re.sub(r"const CACHE = '[^']*';", f"const CACHE = 'daywork-{tag}';", sw, count=1)
    io.open('daywork/sw.js', 'w', encoding='utf-8').write(sw)

    print(f'daywork 주소 갱신: {changed}개 파일 (?v={tag}), cache: daywork-{tag}')


def stamp_guide_urls(tag):
    """guide/ 쪽 주소에도 같은 도장을 찍는다.

    guide/index.html 은 `../src/guide/ui.js` 로, 모듈끼리는 `./assign.js` 나
    `../plate.js` 로 서로를 부른다. 세 모양을 다 갈아끼운다.
    """
    paths = ['guide/index.html'] + [f'src/guide/{m}' for m in GUIDE_MODULES]
    changed = 0

    for path in paths:
        try:
            text = io.open(path, encoding='utf-8').read()
        except FileNotFoundError:
            continue
        original = text
        for asset in GUIDE_ASSETS:
            text = re.sub(
                r'((?:\./|\.\./src/guide/)%s)(\?v=\d+)?' % re.escape(asset),
                lambda m: m.group(1) + '?v=' + tag,
                text,
            )
        for asset in ['plate.js', 'voice.js', 'store.js']:      # 공용 모듈
            text = re.sub(
                r'((?:\.\./)%s)(\?v=\d+)?' % re.escape(asset),
                lambda m: m.group(1) + '?v=' + tag,
                text,
            )
        if text != original:
            io.open(path, 'w', encoding='utf-8').write(text)
            changed += 1

    print(f'guide 주소 갱신: {changed}개 파일 (?v={tag})')


def stamp_module_urls(tag):
    """모듈·스타일 주소에 버전을 붙인다.

    ES 모듈과 CSS 는 페이지를 새로고침해도 브라우저가 캐시해 둔 것을 그대로 쓴다.
    파일은 새로 올라갔는데 실행되는 코드는 옛것인 상황이 이래서 생긴다.
    주소가 바뀌면 다른 파일로 보므로 반드시 새로 받아간다.
    """
    paths = ['index.html'] + [f'src/{m}' for m in MODULES]
    changed = 0

    for path in paths:
        try:
            text = io.open(path, encoding='utf-8').read()
        except FileNotFoundError:
            continue
        original = text
        for asset in ASSETS:
            # src/app.js  또는  ./app.js  뒤의 기존 ?v=... 를 갈아끼운다
            text = re.sub(
                r'((?:\./|src/)%s)(\?v=\d+)?' % re.escape(asset),
                lambda m: m.group(1) + '?v=' + tag,
                text,
            )
        if text != original:
            io.open(path, 'w', encoding='utf-8').write(text)
            changed += 1

    print(f'모듈·스타일 주소 갱신: {changed}개 파일 (?v={tag})')


def main():
    # 어느 앱에 도장을 찍을지. 인자가 없으면 둘 다 (잊고 안 찍는 쪽이 더 위험하다).
    args = sys.argv[1:]
    only = args[args.index('--only') + 1] if '--only' in args else None
    if only not in (None, 'yard', 'daywork'):
        raise SystemExit("--only 는 yard 또는 daywork")
    do_yard = only in (None, 'yard')
    do_daywork = only in (None, 'daywork')

    tag = datetime.now(KST).strftime('%Y%m%d%H%M')
    build = datetime.now(KST).strftime('%Y-%m-%d %H:%M')

    if do_daywork:
        stamp_daywork_urls(tag, build)
    if not do_yard:
        return

    # 커밋 해시는 이 파일을 만든 시점 기준이라 헷갈린다. 배포 시각만 남긴다.
    with io.open('src/build.js', 'w', encoding='utf-8') as f:
        f.write('// 자동 생성 파일 — `python tools/stamp_build.py` 로 갱신.\n')
        f.write(f"export const BUILD = '{build}';\n")

    # 앱이 실행할 때마다 캐시를 건너뛰고 받아와 지금 것과 비교하는 파일
    with io.open('version.json', 'w', encoding='utf-8') as f:
        f.write('{"build": "%s"}\n' % build)

    stamp_module_urls(tag)
    stamp_guide_urls(tag)

    # 서비스 워커 캐시 이름을 바꿔 옛 캐시를 확실히 버리게 한다
    sw = io.open('sw.js', encoding='utf-8').read()
    cache_id = datetime.now(KST).strftime('%Y%m%d%H%M')
    sw = re.sub(r"const CACHE = '[^']*';", f"const CACHE = 'busyard-{cache_id}';", sw, count=1)
    io.open('sw.js', 'w', encoding='utf-8').write(sw)

    print(f'build: {build}')
    print(f'cache: busyard-{cache_id}')


if __name__ == '__main__':
    main()
