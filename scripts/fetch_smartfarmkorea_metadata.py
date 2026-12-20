"""공식 검색 결과의 메타데이터만 로컬 비공개 캐시에 저장한다. 다운로드/로그인 없음."""
from pathlib import Path
from html.parser import HTMLParser
import json
import re
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / 'reports/smartfarmkorea_private'


class Cards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.cards = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'li':
            self.stack.append({'text': [], 'attributes': None})
        if 'go-detail-button' in attrs.get('class', '') and self.stack:
            self.stack[-1]['attributes'] = {k: v for k, v in attrs.items() if k.startswith('data-')}

    def handle_data(self, data):
        for node in self.stack:
            node['text'].append(data.strip())

    def handle_endtag(self, tag):
        if tag == 'li' and self.stack:
            node = self.stack.pop()
            if node['attributes']:
                node['text'] = re.sub(r'\s+', ' ', ' '.join(node['text'])).strip()
                self.cards.append(node)


def main():
    PRIVATE.mkdir(parents=True, exist_ok=True)
    cards = []
    urls = []
    for page in (1, 2):
        params = dict(menuId='M11040101', searchItemList='080300', searchMngYrList='2024', currentPage=page)
        url = 'https://smartfarmkorea.net/datamart/fclty/list.do?' + urlencode(params)
        html = urlopen(url, timeout=30).read().decode('utf-8')
        (PRIVATE / f'official_tomato_2024_page{page}.html').write_text(html, encoding='utf-8')
        parser = Cards()
        parser.feed(html)
        cards.extend(dict(page=page, position=i, **c) for i, c in enumerate(parser.cards, 1))
        urls.append(url)
    result = dict(source_urls=urls, collected_on='2026-12-19', cards=cards,
                  rights='공식 공개 검색 메타데이터 확인; 원자료 재배포 권한은 별도 미확인')
    (PRIVATE / 'official_metadata.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(pages=len(urls), cards=len(cards), keys=list(cards[0]['attributes']) if cards else [])))


if __name__ == '__main__':
    main()
