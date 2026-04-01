"""Fix corrupted fetcher.py by rebuilding the __init__ feed section."""
import re

with open('src/news/fetcher.py', 'r', encoding='utf-8') as f:
    content = f.read()

# Normalize line endings
content = content.replace('\r\n', '\n')

# Split into lines
lines = content.split('\n')

# Find the line numbers we need
rss_feeds_close = None
english_india_start = None
fetch_method_start = None

for i, line in enumerate(lines):
    s = line.strip()
    if s == '}' and rss_feeds_close is None and i > 15:
        # First closing brace after rss_feeds
        rss_feeds_close = i
    if 'self.english_india_feeds' in line:
        english_india_start = i
    if 'def fetch_rss_feed(' in line:
        fetch_method_start = i

print(f"rss_feeds closes at line {rss_feeds_close+1}")
print(f"english_india_feeds at line {english_india_start+1}")
print(f"fetch_rss_feed at line {fetch_method_start+1}")

# Keep: lines 0 to rss_feeds_close (inclusive) = the imports + rss_feeds dict
# Replace: rss_feeds_close+1 to english_india_start-1 with clean language feeds
# Keep: english_india_start onwards

CLEAN_FEEDS = '''
        self.chinese_feeds = {
            "36Kr": "https://36kr.com/feed",
            "JiQiZhiXin": "https://www.jiqizhixin.com/rss",
            "Leiphone": "https://www.leiphone.com/feed",
            "iFeng Tech": "https://tech.ifeng.com/rss/index.xml",
            "Sina Tech": "http://rss.sina.com.cn/tech/rollnews.xml",
            "Google News AI (CN)": "https://news.google.com/rss/search?q=%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD+AI&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
            "Google News LLM (CN)": "https://news.google.com/rss/search?q=%E5%A4%A7%E6%A8%A1%E5%9E%8B+GPT+Claude&hl=zh-CN&gl=CN&ceid=CN:zh-Hans",
        }

        self.japanese_feeds = {
            "ITmedia AI+": "https://rss.itmedia.co.jp/rss/2.0/aiplus.xml",
            "Nikkei xTECH": "https://xtech.nikkei.com/rss/index.rdf",
            "ASCII.jp AI": "https://ascii.jp/elem/000/004/000/4000000/index-2.xml",
            "Impress Watch": "https://www.watch.impress.co.jp/data/rss/1.0/ipw/feed.rdf",
            "Google News AI (JP)": "https://news.google.com/rss/search?q=%E4%BA%BA%E5%B7%A5%E7%9F%A5%E8%83%BD+AI&hl=ja&gl=JP&ceid=JP:ja",
        }

        self.french_feeds = {
            "L'Usine Digitale": "https://www.usine-digitale.fr/rss/intelligence-artificielle.xml",
            "01net": "https://www.01net.com/rss/actualites/",
            "Frandroid": "https://www.frandroid.com/feed",
            "BFM Tech": "https://www.bfmtv.com/rss/tech/",
            "Google News AI (FR)": "https://news.google.com/rss/search?q=intelligence+artificielle&hl=fr&gl=FR&ceid=FR:fr",
        }

        self.spanish_feeds = {
            "Xataka": "https://www.xataka.com/tag/inteligencia-artificial/rss2.xml",
            "Hipertextual": "https://hipertextual.com/feed",
            "Genbeta": "https://www.genbeta.com/tag/inteligencia-artificial/rss2.xml",
            "Google News AI (ES)": "https://news.google.com/rss/search?q=inteligencia+artificial&hl=es&gl=ES&ceid=ES:es",
        }

        self.german_feeds = {
            "Heise Online": "https://www.heise.de/rss/heise-atom.xml",
            "t3n Digital Pioneers": "https://t3n.de/tag/kuenstliche-intelligenz/feed/",
            "Golem.de": "https://rss.golem.de/rss.php?feed=RSS2.0",
            "Computerwoche": "https://www.computerwoche.de/rss/feed/computerwoche-alle",
            "Google News AI (DE)": "https://news.google.com/rss/search?q=k%C3%BCnstliche+intelligenz&hl=de&gl=DE&ceid=DE:de",
        }

        self.korean_feeds = {
            "Chosun Biz Tech": "https://biz.chosun.com/rss/tech.xml",
            "ZDNet Korea": "https://zdnet.co.kr/rss/",
            "ETNews": "https://rss.etnews.com/Section901.xml",
            "Korean AI News": "https://www.aitimes.kr/rss/allArticle.xml",
            "Google News AI (KR)": "https://news.google.com/rss/search?q=%EC%9D%B8%EA%B3%B5%EC%A7%80%EB%8A%A5&hl=ko&gl=KR&ceid=KR:ko",
        }

        self.portuguese_feeds = {
            "TecMundo": "https://www.tecmundo.com.br/rss",
            "Olhar Digital": "https://olhardigital.com.br/feed/",
            "Canaltech": "https://canaltech.com.br/rss/",
            "Exame": "https://exame.com/feed/tecnologia/",
            "Google News AI (BR)": "https://news.google.com/rss/search?q=intelig%C3%AAncia+artificial&hl=pt-BR&gl=BR&ceid=BR:pt-419",
        }

        self.italian_feeds = {
            "Il Sole 24 Ore Tech": "https://www.ilsole24ore.com/rss/tecnologia.xml",
            "Punto Informatico": "https://www.punto-informatico.it/feed/",
            "Tom's Hardware IT": "https://www.tomshw.it/feed",
            "Wired Italia": "https://www.wired.it/feed/rss",
            "Google News AI (IT)": "https://news.google.com/rss/search?q=intelligenza+artificiale&hl=it&gl=IT&ceid=IT:it",
        }

        self.russian_feeds = {
            "Habr": "https://habr.com/ru/rss/all/",
            "CNews": "https://www.cnews.ru/inc/rss/news.xml",
            "Roem.ru": "https://roem.ru/feed/",
            "VC.ru": "https://vc.ru/rss/all",
            "Google News AI (RU)": "https://news.google.com/rss/search?q=%D0%B8%D1%81%D0%BA%D1%83%D1%81%D1%81%D1%82%D0%B2%D0%B5%D0%BD%D0%BD%D1%8B%D0%B9+%D0%B8%D0%BD%D1%82%D0%B5%D0%BB%D0%BB%D0%B5%D0%BA%D1%82&hl=ru&gl=RU&ceid=RU:ru",
        }

        self.dutch_feeds = {
            "Tweakers": "https://feeds.feedburner.com/tweakers/mixed",
            "Computable": "https://www.computable.nl/rss.xml",
            "Dutch IT Channel": "https://dutchitchannel.nl/feed/",
            "Google News AI (NL)": "https://news.google.com/rss/search?q=kunstmatige+intelligentie&hl=nl&gl=NL&ceid=NL:nl",
        }

        self.arabic_feeds = {
            "Arageek": "https://www.arageek.com/feed",
            "Tech Wd": "https://www.tech-wd.com/feed/",
            "Google News AI (AR)": "https://news.google.com/rss/search?q=%D8%A7%D9%84%D8%B0%D9%83%D8%A7%D8%A1+%D8%A7%D9%84%D8%A7%D8%B5%D8%B7%D9%86%D8%A7%D8%B9%D9%8A&hl=ar&gl=SA&ceid=SA:ar",
        }

        self.hindi_feeds = {
            "Jagran Josh Tech": "https://www.jagranjosh.com/rss/tech.xml",
            "NDTV Gadgets": "https://feeds.feedburner.com/ndtvgadgets-latest",
            "Google News AI (HI)": "https://news.google.com/rss/search?q=%E0%A4%95%E0%A5%83%E0%A4%A4%E0%A5%8D%E0%A4%B0%E0%A4%BF%E0%A4%AE+%E0%A4%AC%E0%A5%81%E0%A4%A6%E0%A5%8D%E0%A4%A7%E0%A4%BF%E0%A4%AE%E0%A4%A4%E0%A5%8D%E0%A4%A4%E0%A4%BE&hl=hi&gl=IN&ceid=IN:hi",
        }
'''

# Build new content
before = '\n'.join(lines[:rss_feeds_close+1])
after = '\n'.join(lines[english_india_start:])

new_content = before + '\n' + CLEAN_FEEDS + '\n' + after

# Write back
with open('src/news/fetcher.py', 'w', encoding='utf-8', newline='\n') as f:
    f.write(new_content)

# Verify
import ast
ast.parse(new_content)
print("DONE - file fixed and syntax verified!")
