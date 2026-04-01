import re
import requests
from typing import List, Dict, Optional
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
from urllib.parse import urlparse, urlunparse
from ..logger import setup_logger
from .story_history import dedupe_story_items, stories_match

logger = setup_logger(__name__)

class NewsFetcher:
    def __init__(self):
        self.rss_feeds = {
            "TechCrunch AI": "https://techcrunch.com/category/artificial-intelligence/feed/",
            "VentureBeat AI": "https://venturebeat.com/category/ai/feed",
            "MIT Technology Review": "https://www.technologyreview.com/feed/",
            "Ars Technica AI": "https://arstechnica.com/tag/ai/feed/",
            "Wired AI": "https://www.wired.com/feed/tag/ai/latest/rss",
            "The Next Web": "https://thenextweb.com/feed",
            "The Verge AI": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
            "Engadget AI": "https://www.engadget.com/tag/ai/rss.xml",
            "OpenAI Blog": "https://openai.com/blog/rss/",
            "Google AI Blog": "https://blog.google/technology/ai/rss/",
            "Hacker News AI": "https://hnrss.org/newest?q=AI",
            "Meta AI Blog": "https://ai.meta.com/blog/rss/",
            "Microsoft AI Blog": "https://blogs.microsoft.com/ai/feed/",
            "Healthcare IT News AI": "https://www.healthcareitnews.com/taxonomy/term/31/feed",
            "eSchool News Top News": "http://www.eschoolnews.com/category/top-news/feed/",
            "eSchool News Teaching and Learning": "https://www.eschoolnews.com/teaching-and-learning/feed/",
            "NVIDIA Technical Blog": "https://developer.nvidia.com/blog/category/generative-ai/feed/",
            "Hugging Face Blog": "https://huggingface.co/blog/feed.xml",
            "Google Research": "https://blog.research.google/feeds/posts/default",
            "DeepMind Blog": "https://deepmind.google/blog/rss.xml",
            "Microsoft Research": "https://www.microsoft.com/en-us/research/feed/",
            "AWS Machine Learning": "https://aws.amazon.com/blogs/machine-learning/feed/",
            "IBM Research": "https://research.ibm.com/blog/rss",
            "InfoQ AI/ML": "https://feed.infoq.com/ai-ml/news.rss",
            "MarkTechPost": "https://www.marktechpost.com/category/artificial-intelligence/feed/",
            "Towards Data Science": "https://towardsdatascience.com/feed/tagged/artificial-intelligence",
            "arXiv AI": "https://rss.arxiv.org/rss/cs.AI",
            "arXiv Machine Learning": "https://rss.arxiv.org/rss/cs.LG",
            "arXiv Computer Vision": "https://rss.arxiv.org/rss/cs.CV",
            "arXiv NLP": "https://rss.arxiv.org/rss/cs.CL",
            "Robotics Business Review": "https://www.roboticsbusinessreview.com/feed/",
            "Autonomous Vehicle News": "https://www.autonomousvehicleinternational.com/feed",
            "EdSurge Articles": "https://www.edsurge.com/articles_rss.rss",
            "Google News Global EdTech": "https://news.google.com/rss/search?q=%28edtech+OR+%22education+technology%22+OR+%22learning+platform%22+OR+classroom+OR+tutoring+OR+assessment+OR+skilling+OR+upskilling%29+%28AI+OR+GenAI+OR+ChatGPT+OR+Gemini+OR+%22artificial+intelligence%22%29+when%3A2d&hl=en-US&gl=US&ceid=US%3Aen",
            "Google News Global Higher Education AI": "https://news.google.com/rss/search?q=%28%22higher+education%22+OR+university+OR+college+OR+campus+OR+student+OR+teacher+OR+curriculum+OR+assessment%29+%28AI+OR+GenAI+OR+edtech+OR+ChatGPT+OR+Gemini+OR+%22artificial+intelligence%22%29+when%3A2d&hl=en-US&gl=US&ceid=US%3Aen",
        }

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

        self.english_india_feeds = {
            "Economic Times AI": "https://economictimes.indiatimes.com/ai/rssfeeds/119215726.cms",
            "ETEducation EdTech": "https://education.economictimes.indiatimes.com/rss/edutech",
            "ETEducation Emerging Technologies": "https://education.economictimes.indiatimes.com/rss/emerging-technologies",
            "ETEducation Industry": "https://education.economictimes.indiatimes.com/rss/industry",
            "Economic Times Tech": "https://economictimes.indiatimes.com/tech/rssfeeds/13357270.cms",
            "Google News ET Education AI & EdTech": "https://news.google.com/rss/search?q=site%3Aeducation.economictimes.indiatimes.com+%28AI+OR+%22artificial+intelligence%22+OR+GenAI+OR+ChatGPT+OR+Gemini+OR+edtech+OR+%22education+technology%22%29+when%3A2d&hl=en-IN&gl=IN&ceid=IN%3Aen",
            "Google News India AI": "https://news.google.com/rss/search?q=%28AI+OR+%22artificial+intelligence%22+OR+GenAI+OR+LLM+OR+agents%29+India+when%3A2d&hl=en-IN&gl=IN&ceid=IN%3Aen",
            "Google News India EdTech": "https://news.google.com/rss/search?q=%28edtech+OR+%22education+technology%22+OR+%22learning+platform%22+OR+Byju%27s+OR+upGrad+OR+Unacademy+OR+%22Physics+Wallah%22+OR+Vedantu%29+India+when%3A2d&hl=en-IN&gl=IN&ceid=IN%3Aen",
        }

    def fetch_recent_news(self, language: str = "en", topics: Optional[List[str]] = None, max_items_per_source: int = 20, max_age_hours: int = 48) -> Dict[str, List[Dict[str, str]]]:
        logger.info(f"Fetching recent news. Language: {language}, Max age: {max_age_hours}h")
        all_news = {"international": [], "domestic": []}
        
        for source_name, feed_url in self.rss_feeds.items():
            items = self.fetch_rss_feed(feed_url, max_items_per_source)
            for item in items:
                item['source'] = source_name
                all_news['international'].append(item)
                
        language_feeds_map = {
            "en": self.english_india_feeds,
            "zh": self.chinese_feeds,
            "ja": self.japanese_feeds,
            "fr": self.french_feeds,
            "es": self.spanish_feeds,
            "de": self.german_feeds,
            "ko": self.korean_feeds,
            "pt": self.portuguese_feeds,
            "it": self.italian_feeds,
            "ru": self.russian_feeds,
            "nl": self.dutch_feeds,
            "ar": self.arabic_feeds,
            "hi": self.hindi_feeds,
        }
        
        feeds = language_feeds_map.get(language)
        if not feeds:
            logger.warning(f"No domestic feeds configured for language: {language}, using international only")
        else:
            for source_name, feed_url in feeds.items():
                items = self.fetch_rss_feed(feed_url, max_items_per_source)
                for item in items:
                    item['source'] = source_name
                    all_news['domestic'].append(item)
                    
        all_news['international'] = self._filter_and_rank_news(
            all_news['international'], max_age_hours=max_age_hours, is_domestic=False
        )
        all_news['domestic'] = self._filter_and_rank_news(
            all_news['domestic'], max_age_hours=max_age_hours, is_domestic=True
        )
        logger.info(f"Fetched {len(all_news['international'])} international news items and {len(all_news['domestic'])} domestic ({language}) news items")
        return all_news

    def format_news_for_summary(self, news_data: Dict[str, List[Dict[str, str]]]) -> str:
        formatted = "# Recent AI News Items to Summarize\n\n"
        
        if news_data['international']:
            formatted += "## International News\n\n"
            for i, item in enumerate(news_data['international'], 1):
                formatted += f"### {i}. {item['title']}\n"
                formatted += f"**Source:** {item['source']}\n"
                if item['description']:
                    formatted += f"**Description:** {item['description'][:300]}...\n"
                formatted += f"**Link:** {item['link']}\n"
                if item['published']:
                    formatted += f"**Published:** {item['published']}\n"
                formatted += "\n"
                
        if news_data['domestic']:
            formatted += "## Domestic News\n\n"
            for i, item in enumerate(news_data['domestic'], 1):
                formatted += f"### {i}. {item['title']}\n"
                formatted += f"**Source:** {item['source']}\n"
                if item['description']:
                    formatted += f"**Description:** {item['description'][:300]}...\n"
                formatted += f"**Link:** {item['link']}\n"
                if item['published']:
                    formatted += f"**Published:** {item['published']}\n"
                formatted += "\n"
        return formatted

    def fetch_rss_feed(self, feed_url: str, max_items: int = 20) -> List[Dict[str, str]]:
        try:
            logger.info(f"Fetching RSS feed: {feed_url}")
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
            response = requests.get(feed_url, headers=headers, timeout=10)
            response.raise_for_status()
            root = ET.fromstring(response.content)
            items = []
            
            if root.tag == 'rss':
                namespace = {
                    'dc': 'http://purl.org/dc/elements/1.1/',
                    'atom': 'http://www.w3.org/2005/Atom',
                }
                news_items = root.findall('.//item')[:max_items]
                for item in news_items:
                    title = item.find('title')
                    link = item.find('link')
                    description = item.find('description')

                    items.append({
                        'title': title.text if title is not None else '',
                        'link': link.text if link is not None else '',
                        'description': self._clean_html(description.text if description is not None else ''),
                        'published': self._extract_rss_published(item, namespace),
                    })
            else:
                namespace = {'atom': 'http://www.w3.org/2005/Atom'}
                entries = root.findall('.//atom:entry', namespace)[:max_items]
                for entry in entries:
                    title = entry.find('atom:title', namespace)
                    link = entry.find('atom:link', namespace)
                    summary = entry.find('atom:summary', namespace)
                    updated = entry.find('atom:updated', namespace)
                    
                    items.append({
                        'title': title.text if title is not None else '',
                        'link': link.get('href', '') if link is not None else '',
                        'description': self._clean_html(summary.text if summary is not None else ''),
                        'published': self._extract_atom_published(entry, namespace),
                    })
                    
            logger.info(f"Fetched {len(items)} items from RSS feed")
            return items
        except Exception as e:
            logger.error(f"Failed to fetch RSS feed {feed_url}: {str(e)}")
            return []

    def _clean_html(self, text: Optional[str]) -> str:
        if not text:
            return ""
        clean = re.compile('<.*?>')
        return re.sub(clean, '', text).strip()
        
    def _extract_rss_published(self, item: ET.Element, namespace: Dict[str, str]) -> str:
        candidates = [item.find('pubDate'), item.find('dc:date', namespace)]
        for candidate in candidates:
            if candidate is not None and candidate.text:
                return candidate.text
        return ""
        
    def _extract_atom_published(self, entry: ET.Element, namespace: Dict[str, str]) -> str:
        candidates = [entry.find('atom:published', namespace), entry.find('atom:updated', namespace)]
        for candidate in candidates:
            if candidate is not None and candidate.text:
                return candidate.text
        return ""

    def _filter_and_rank_news(self, items: List[Dict[str, str]], max_age_hours: int = 48, is_domestic: bool = False) -> List[Dict[str, str]]:
        deduped = dedupe_story_items(items)
        now = datetime.now(timezone.utc)
        recent_items = []
        for item in deduped:
            pub_date = item.get('published', '')
            if pub_date:
                try:
                    dt = parsedate_to_datetime(pub_date)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    age = now - dt
                    if age <= timedelta(hours=max_age_hours):
                        recent_items.append(item)
                except Exception:
                    recent_items.append(item)
            else:
                recent_items.append(item)
        return recent_items

    def verify_item_freshness(self, item: Dict[str, str], max_age_hours: int = 48, now: Optional[datetime] = None) -> Optional[Dict[str, float]]:
        now_dt = now or datetime.now(timezone.utc)
        pub_date = item.get('published', '')
        if not pub_date:
            return {"published_iso": now_dt.isoformat(), "age_hours": 0.0}
            
        try:
            dt = parsedate_to_datetime(pub_date)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            else:
                dt = dt.astimezone(timezone.utc)
                
            age = now_dt - dt
            age_hours = age.total_seconds() / 3600.0
            
            if age_hours <= max_age_hours and age_hours >= -24.0:
                return {"published_iso": dt.isoformat(), "age_hours": max(0.0, age_hours)}
            return None
        except Exception:
            return {"published_iso": now_dt.isoformat(), "age_hours": 0.0}

