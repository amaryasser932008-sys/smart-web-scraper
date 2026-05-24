from bs4 import BeautifulSoup
import re
from urllib.parse import urlparse, urljoin
import logging
from DrissionPage import ChromiumPage, ChromiumOptions
import time
import gc
import json
import random
from functools import wraps
import os

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

NEXT_PAGE_TEXTS = [
    'next', 'التالي', 'التالية', 'الصفحة التالية',
    '›', '»', '→', '>', '>>', 'load more', 'المزيد',
    'next page', 'show more', 'more', 'suivant', 'weiter',
    'view more', 'browse more', 'load more products'
]

# ---------- helper classes ----------
class MemoryManager:
    @staticmethod
    def cleanup():
        gc.collect()

class PriceDetector:
    PRICE_RE = re.compile(
        r'(?:\$|€|£|\bEGP\b|ج\.م|جنيه|\bJD\b|\bSAR\b|ر\.س|\bAED\b|د\.إ|\bRs\b|\bKD\b|\bLE\b)\s*[\d,]+(?:\.\d+)?'
        r'|[\d,]+(?:\.\d+)?\s*(?:\bEGP\b|\bUSD\b|\bEUR\b|\bGBP\b|\bSAR\b|\bAED\b|\bLE\b|ج\.م|جنيه|ر\.س|د\.إ)',
        re.IGNORECASE
    )
    NUM_RE = re.compile(r'[\d,]+\.?\d*')
    DISCOUNT_KEYWORDS = ['was', 'before', 'discount', 'sale', 'save', 'off', 'خصم', 'قبل', 'وفر']
    SHIPPING_KEYWORDS = ['shipping', 'delivery', 'شحن', 'توصيل']
    INSTALLMENT_KEYWORDS = ['installment', 'monthly', 'per month', 'قسط', 'شهري']

    @classmethod
    def extract_best_price(cls, text_elements, title_text=""):
        candidates = []
        for text in text_elements:
            text = text.strip()
            if not text or len(text) > 100:
                continue
            lower = text.lower()
            if any(kw in lower for kw in cls.DISCOUNT_KEYWORDS + cls.SHIPPING_KEYWORDS + cls.INSTALLMENT_KEYWORDS):
                continue
            matches = cls.PRICE_RE.findall(text)
            for match in matches:
                numeric = cls._to_number(match)
                if numeric > 0:
                    candidates.append((numeric, match, len(text)))
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[2])
        for num, price_str, _ in candidates:
            if str(num) in title_text:
                return price_str
        return candidates[0][1]

    @classmethod
    def _to_number(cls, price_str):
        m = cls.NUM_RE.search(price_str)
        if m:
            try:
                return float(m.group(0).replace(',', ''))
            except ValueError:
                pass
        return 0.0

class DeduplicationManager:
    def __init__(self):
        self.seen_hashes = set()

    def _normalize_url(self, url):
        parsed = urlparse(url)
        clean = f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"
        return clean

    def _generate_hash(self, normalized_url, title, price_str, image_url):
        combined = f"{normalized_url}|{title.strip().lower()}|{price_str}|{image_url}"
        return hash(combined)

    def is_duplicate(self, product_url, title, price_str, image_url):
        normalized = self._normalize_url(product_url)
        product_hash = self._generate_hash(normalized, title, price_str, image_url)
        if product_hash in self.seen_hashes:
            return True
        self.seen_hashes.add(product_hash)
        return False

class ProductValidator:
    JUNK_TITLES = {
        'cart', 'shop', 'login', 'register', 'sign in', 'sign up',
        'home', 'about', 'contact', 'search', 'menu', 'close',
        'السلة', 'تسجيل الدخول', 'تسجيل', 'الرئيسية', 'اتصل بنا',
        'بحث', 'القائمة', 'إغلاق', 'my account', 'حسابي',
        'wishlist', 'checkout', 'الدفع', 'المفضلة',
    }
    MIN_TITLE_LENGTH = 3

    @classmethod
    def is_valid_product(cls, title, price_str, image_url):
        if not title or len(title.strip()) < cls.MIN_TITLE_LENGTH:
            return False
        if title.strip().lower() in cls.JUNK_TITLES:
            return False
        if not price_str:
            return False
        if not image_url or len(image_url) < 10:
            return False
        return True

# ---------- SmartScraper ----------
class SmartScraper:
    def __init__(self):
        self.page = None
        self.current_domain = None
        self.stop_requested = False
        self.dedup = DeduplicationManager()
        self.price_detector = PriceDetector()
        self.validator = ProductValidator()
        self.memory = MemoryManager()
        self.user_agents = [
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36 Edg/123.0.0.0'
        ]
        self._prev_product_count = 0

    def _is_valid_url(self, url):
        try:
            result = urlparse(url)
            return all([result.scheme, result.netloc])
        except ValueError:
            return False

    # ---------- browser start / stealth ----------
    def start_browser(self, target_url):
        if not self._is_valid_url(target_url):
            raise ValueError("Invalid URL provided")
        self.current_domain = urlparse(target_url).netloc
        logger.info(f"Starting browser for: {target_url}")

        try:
            co = ChromiumOptions().auto_port()
            co.set_browser_path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
            co.headless(False)

            # -- permanent profile for Cloudflare --
            user_data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "browser_profile")
            os.makedirs(user_data_dir, exist_ok=True)
            co.set_argument(f'--user-data-dir={user_data_dir}')
            co.set_argument('--profile-directory=Default')

            co.set_argument('--disable-blink-features=AutomationControlled')
            co.set_argument('--disable-infobars')
            co.set_argument('--no-sandbox')
            co.set_argument('--disable-dev-shm-usage')
            co.set_argument('--disable-web-security')
            co.set_argument('--disable-features=IsolateOrigins,site-per-process')
            co.set_argument('--disable-extensions')
            co.set_argument('--disable-background-networking')
            co.set_argument('--lang=en-US,en;q=0.9')
            co.set_argument('--window-size=1920,1080')
            co.set_user_agent(random.choice(self.user_agents))

            self.page = ChromiumPage(co)

            self._apply_stealth()
            self._inject_network_listener()

            try:
                self.page.get(target_url, timeout=3)
            except Exception:
                logger.warning("Page load timed out – browser is open, continue manually.")

            self._dismiss_popups()
            return {"status": "success", "message": "Browser opened successfully."}
        except Exception as e:
            logger.error(f"Failed to start browser: {e}")
            raise

    def _apply_stealth(self):
        self.page.run_js("""
            delete window.navigator.__proto__.webdriver;
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined, configurable: true});

            window.chrome = {
                runtime: {
                    onConnect: { addListener: () => {} },
                    onMessage: { addListener: () => {} }
                },
                loadTimes: function(){},
                csi: function(){},
                app: {}
            };

            const origQuery = window.navigator.permissions.query;
            window.navigator.permissions.query = (params) => {
                if (params.name === 'notifications') {
                    return Promise.resolve({ state: Notification.permission });
                }
                return origQuery(params);
            };

            Object.defineProperty(navigator, 'maxTouchPoints', { get: () => 1 });
            Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
            Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
            Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });

            const getParameter = WebGLRenderingContext.prototype.getParameter;
            WebGLRenderingContext.prototype.getParameter = function(parameter) {
                if (parameter === 37445) return 'Intel Inc.';
                if (parameter === 37446) return 'Intel Iris OpenGL Engine';
                return getParameter.call(this, parameter);
            };
            const origToDataURL = HTMLCanvasElement.prototype.toDataURL;
            HTMLCanvasElement.prototype.toDataURL = function(type) {
                if (type === 'image/png' && this.width === 220 && this.height === 30) {
                    const ctx = this.getContext('2d');
                    if (ctx) { ctx.fillStyle = 'rgba(255,255,255,0.01)'; ctx.fillRect(0,0,220,30); }
                }
                return origToDataURL.apply(this, arguments);
            };
        """)

    # ---------- network interceptor (updated targets) ----------
    def _inject_network_listener(self):
        js_code = """
        window.__capturedResponses = [];
        window.__capturedCount = 0;

        const TARGETS = [
            'mtop.alibaba.wireless',
            'gw.aliexpress.com',
            'acs.m.taobao.com',
            '/api/products',
            '/product/list',
            '/search/product',
            '/fn/search-pc/',         // AliExpress new
            '/list/products',         // generic
            '/recommend/products'     // fallback
        ];

        function shouldCapture(url) {
            const s = String(url || '');
            return TARGETS.some(t => s.includes(t)) || s.includes('aliexpress');
        }

        const origFetch = window.fetch;
        window.fetch = async function(...args) {
            const response = await origFetch.apply(this, args);
            const url = String(args[0] || '');
            if (shouldCapture(url)) {
                const cloned = response.clone();
                cloned.text().then(text => {
                    if (text && text.length > 100) {
                        window.__capturedResponses.push({ url, body: text });
                        window.__capturedCount++;
                    }
                }).catch(() => {});
            }
            return response;
        };

        const origOpen = XMLHttpRequest.prototype.open;
        XMLHttpRequest.prototype.open = function(method, url) {
            this._captureUrl = url;
            origOpen.apply(this, arguments);
        };

        const origSend = XMLHttpRequest.prototype.send;
        XMLHttpRequest.prototype.send = function(body) {
            this.addEventListener('load', function() {
                if (shouldCapture(this._captureUrl)) {
                    if (this.responseText && this.responseText.length > 100) {
                        window.__capturedResponses.push({
                            url: this._captureUrl,
                            body: this.responseText
                        });
                        window.__capturedCount++;
                    }
                }
            });
            origSend.apply(this, arguments);
        };
        """
        self.page.run_js(js_code)

    def _dismiss_popups(self):
        try:
            time.sleep(2)
            close_selectors = [
                'button[aria-label="Close"]', '.close', '.modal-close',
                '.cookie-consent button', '.accept-cookies', '.btn-accept',
                '.popup-close', '[data-dismiss="modal"]', '.modal .close',
                '.btn-close', '.overlay-close'
            ]
            for sel in close_selectors:
                try:
                    elems = self.page.eles(sel, timeout=1)
                    for elem in elems:
                        if elem and elem.offsetParent:
                            elem.click()
                            time.sleep(0.5)
                            break
                except:
                    pass
            self.page.run_js("""
                var el = document.querySelector('.btn-close, .close-layer, .close-btn');
                if(el) el.click();
            """)
        except Exception as e:
            logger.debug(f"Popup dismissal error: {e}")

    # ---------- human-like scroll ----------
    def _scroll_to_bottom(self):
        logger.info("Starting human-like scroll...")
        self.stop_requested = False

        js = """
        return new Promise((resolve) => {
            let sameCount    = 0;
            let prevHeight   = document.body.scrollHeight;
            let totalSteps   = 0;
            let currentPos   = 0;

            const SMALL_STEP_MIN  = 80;
            const SMALL_STEP_MAX  = 220;
            const STEPS_PER_BATCH = 6;
            const PAUSE_AFTER_BATCH = 1200;
            const MAX_SAME        = 6;
            const STEP_DELAY      = 120;

            function randInt(min, max) {
                return Math.floor(Math.random() * (max - min + 1)) + min;
            }

            function tryLoadMore() {
                var btn = document.querySelector(
                    '.load-more, .view-more, [data-action="load-more"], ' +
                    'button[class*="more"], [class*="load-more"]:not(div)'
                );
                if (btn && btn.offsetParent && !btn.disabled) btn.click();
            }

            function scrollBatch(stepsLeft, onDone) {
                if (stepsLeft <= 0 || window.__stopScroll) { onDone(); return; }
                var step = randInt(SMALL_STEP_MIN, SMALL_STEP_MAX);
                currentPos += step;
                window.scrollTo(0, currentPos);
                totalSteps++;
                setTimeout(function() {
                    scrollBatch(stepsLeft - 1, onDone);
                }, randInt(80, STEP_DELAY));
            }

            function nextBatch() {
                if (window.__stopScroll) { resolve(totalSteps); return; }

                tryLoadMore();

                scrollBatch(STEPS_PER_BATCH, function() {
                    setTimeout(function() {
                        var newHeight = document.body.scrollHeight;

                        if (newHeight > prevHeight) {
                            sameCount = 0;
                            prevHeight = newHeight;
                            nextBatch();
                        } else {
                            sameCount++;
                            if (sameCount >= MAX_SAME) {
                                window.scrollTo(0, document.body.scrollHeight);
                                setTimeout(function() {
                                    var finalHeight = document.body.scrollHeight;
                                    if (finalHeight > prevHeight) {
                                        sameCount = 0;
                                        prevHeight = finalHeight;
                                        nextBatch();
                                    } else {
                                        resolve(totalSteps);
                                    }
                                }, 2000);
                            } else {
                                window.scrollBy(0, -randInt(100, 300));
                                setTimeout(nextBatch, 400);
                            }
                        }
                    }, PAUSE_AFTER_BATCH);
                });
            }

            window.__stopScroll = false;
            nextBatch();
        });
        """

        try:
            self.page.run_js("window.__stopScroll = false;")
            total = self.page.run_js(js, timeout=300)
            logger.info(f"Scroll done: {total} steps")
            self.page.run_js('window.scrollTo(0, 0)')
            time.sleep(0.5)
            return total or 0
        except Exception as e:
            logger.error(f"Scroll failed: {e}")
            return 0

    # ---------- main extraction pipeline (includes Next.js support) ----------
    def extract_current_page(self, scroll_first=False):
        if not self.page:
            raise ValueError("Browser is not open.")
        if scroll_first:
            self._scroll_to_bottom()
        current_url = self.page.url
        domain = urlparse(current_url).netloc
        products = []

        # --- NEW: Next.js __NEXT_DATA__ ---
        try:
            next_products = self._extract_next_data(domain)
            products.extend(next_products)
        except Exception as e:
            logger.warning(f"Next.js extraction failed: {e}")

        try:
            network_products = self._extract_from_network_responses(domain)
            products.extend(network_products)
        except Exception as e:
            logger.warning(f"Network extraction failed: {e}")

        try:
            ae_initial = self._extract_aliexpress_initial_data(domain)
            products.extend(ae_initial)
        except Exception as e:
            logger.warning(f"AliExpress initial data extraction failed: {e}")

        try:
            api_products = self._intercept_api_products(domain)
            products.extend(api_products)
        except Exception as e:
            logger.warning(f"API intercept failed: {e}")

        try:
            content = self.page.html
            json_products = self._extract_json_ld_products(content, domain)
            products.extend(json_products)
        except Exception as e:
            logger.warning(f"JSON-LD extraction failed: {e}")

        try:
            content = self.page.html
            bs4_products = self._extract_via_bs4(content, current_url, domain)
            products.extend(bs4_products)
            heavy_products = self._extract_aliexpress_heavy(content, current_url, domain)
            products.extend(heavy_products)
        except Exception as e:
            logger.warning(f"BS4 / heavy extraction failed: {e}")

        if not products:
            try:
                drission_products = self._extract_via_drission(current_url, domain)
                products.extend(drission_products)
            except Exception as e:
                logger.warning(f"DrissionPage extraction failed: {e}")

        unique = []
        seen = set()
        for p in products:
            norm = self.dedup._normalize_url(p['product_url'])
            h = hash(f"{norm}|{p['title'].lower()}|{p['price']}|{p['image_url']}")
            if h not in seen:
                seen.add(h)
                unique.append(p)

        self.memory.cleanup()
        logger.info(f"Extracted {len(unique)} products")
        return unique

    # ---------- Next.js data extractor ----------
    def _extract_next_data(self, domain):
        """Extract from window.__NEXT_DATA__ which React/Next.js sites use."""
        products = []
        try:
            raw = self.page.run_js("return JSON.stringify(window.__NEXT_DATA__ || null);")
            if not raw or raw == 'null':
                return products
            data = json.loads(raw)
            items = self._find_items_in_json(data)
            for item in items:
                p = self._parse_aliexpress_item(item, domain)
                if p:
                    products.append(p)
        except Exception as e:
            logger.debug(f"Next data extraction error: {e}")
        return products

    # ---------- network response extraction ----------
    def _extract_from_network_responses(self, domain):
        products = []
        try:
            responses = self.page.run_js("return window.__capturedResponses || [];")
            if not responses:
                return products
            for resp in responses:
                try:
                    data = json.loads(resp['body'])
                except:
                    continue
                items = self._find_items_in_json(data)
                for item in items:
                    p = self._parse_aliexpress_item(item, domain)
                    if p:
                        products.append(p)
        except Exception as e:
            logger.debug(f"Network response extraction error: {e}")
        return products

    # ---------- AliExpress specific initial data ----------
    def _extract_aliexpress_initial_data(self, domain):
        products = []
        js_vars = [
            'window.runParams',
            'window.__INITIAL_DATA__',
            'window.PageData',
            'window.searchProductList',
            'window._denv',
            'window.__NEXT_DATA__'   # added
        ]
        for var in js_vars:
            try:
                data = self.page.run_js(f"return {var} || null;")
                if data and isinstance(data, dict):
                    items = self._find_items_in_json(data)
                    for item in items:
                        p = self._parse_aliexpress_item(item, domain)
                        if p:
                            products.append(p)
            except Exception:
                continue
        return products

    # ---------- updated item parser (with new price paths) ----------
    def _parse_aliexpress_item(self, item, domain):
        title = (item.get('title') or item.get('subject') or
                 item.get('productTitle') or item.get('name'))
        price_obj = item.get('price') or item.get('salePrice') or {}
        if isinstance(price_obj, dict):
            price_str = (price_obj.get('formattedPrice') or
                         price_obj.get('value') or
                         str(price_obj.get('min', '')))
            # additional paths for new AliExpress
            if not price_str or price_str == 'None':
                intl = price_obj.get('intl', {})
                if isinstance(intl, dict):
                    price_str = intl.get('formattedPrice') or str(intl.get('value', ''))
            if not price_str or price_str == 'None':
                prices = price_obj.get('prices', [])
                if isinstance(prices, list) and prices:
                    p0 = prices[0]
                    price_str = p0.get('formattedPrice') or str(p0.get('value', ''))
        else:
            price_str = str(price_obj)

        image = (item.get('image') or item.get('productImage') or
                 item.get('imageUrl') or item.get('picUrl'))
        product_id = item.get('productId') or item.get('itemId') or item.get('id')
        url = (item.get('url') or item.get('productUrl') or
               item.get('detailUrl'))
        if not url and product_id:
            url = f"https://www.aliexpress.com/item/{product_id}.html"

        if not (title and price_str and image and url):
            return None
        if not self.validator.is_valid_product(str(title), str(price_str), str(image)):
            return None
        if self.dedup.is_duplicate(str(url), str(title), str(price_str), str(image)):
            return None

        return {
            'title': str(title).strip(),
            'price': str(price_str).strip(),
            'image_url': self._fix_image_url(str(image)),
            'product_url': str(url),
            'source_domain': domain,
            'category': 'General',
            'file_type': 'image/jpeg',
            'stock_status': 'Unknown'
        }

    # ---------- JSON key searcher (updated keys) ----------
    def _find_items_in_json(self, data, depth=0):
        if depth > 10:
            return []
        items = []
        if isinstance(data, list):
            for element in data[:150]:
                if isinstance(element, dict):
                    if any(k in element for k in ('title', 'productTitle', 'price', 'productId', 'itemId')):
                        items.append(element)
                    else:
                        items.extend(self._find_items_in_json(element, depth+1))
        elif isinstance(data, dict):
            for key, value in data.items():
                if key in ('items', 'products', 'list', 'result', 'data',
                           'resultList', 'productList', 'searchProductList', 'mods',
                           'itemListProps', 'searchItemCardProps'):   # NEW KEYS
                    if isinstance(value, list):
                        for elem in value:
                            if isinstance(elem, dict) and any(k in elem for k in ('title', 'productTitle', 'price')):
                                items.append(elem)
                    elif isinstance(value, dict):
                        items.extend(self._find_items_in_json(value, depth+1))
                elif isinstance(value, (dict, list)):
                    items.extend(self._find_items_in_json(value, depth+1))
        return items

    # ---------- preloaded state extraction ----------
    def _intercept_api_products(self, domain):
        try:
            js_data = self.page.run_js("""
                return (window.__INITIAL_STATE__ || window.__PRELOADED_STATE__ || window.__DATA__) || null;
            """)
            if isinstance(js_data, dict):
                items = self._find_items_in_json(js_data)
                products = []
                for item in items:
                    p = self._parse_aliexpress_item(item, domain)
                    if p:
                        products.append(p)
                return products
        except Exception as e:
            logger.debug(f"API intercept error: {e}")
        return []

    # ---------- AliExpress heavy DOM parser ----------
    def _extract_aliexpress_heavy(self, content, current_url, domain):
        soup = BeautifulSoup(content, 'lxml')
        products = []
        cards = soup.select('[class*="product-snippet"]') or soup.select('[class*="list-item"]') or soup.select('[class*="product-item"]')
        if not cards:
            cards = soup.find_all('div', class_=re.compile(r'product|item|card', re.IGNORECASE))

        for card in cards:
            try:
                link_tag = card.find('a', href=True)
                if not link_tag:
                    continue
                product_url = urljoin(current_url, link_tag['href'])
                title_el = card.find(['h3', 'h2', 'h1', 'span', 'div'], class_=re.compile(r'title', re.IGNORECASE))
                title = title_el.get_text(strip=True) if title_el else link_tag.get_text(strip=True)
                if not title or len(title) < 3:
                    continue
                price_el = card.find(class_=re.compile(r'price|current-price', re.IGNORECASE))
                price_str = price_el.get_text(strip=True) if price_el else None
                if not price_str:
                    price_str = self.price_detector.extract_best_price([card.get_text(separator=' ', strip=True)], title)
                if not price_str:
                    continue
                img = card.find('img')
                image_url = ""
                if img:
                    src = img.get('src') or img.get('data-src') or img.get('srcset')
                    if src:
                        image_url = self._fix_image_url(src.split(',')[0].split(' ')[0].strip())
                if not image_url:
                    continue
                if not self.validator.is_valid_product(title, price_str, image_url):
                    continue
                if self.dedup.is_duplicate(product_url, title, price_str, image_url):
                    continue
                products.append({
                    'title': title,
                    'price': price_str,
                    'image_url': image_url,
                    'product_url': product_url,
                    'source_domain': domain,
                    'category': 'General',
                    'file_type': 'image/jpeg',
                    'stock_status': 'Unknown'
                })
            except Exception as e:
                logger.debug(f"AliExpress heavy card error: {e}")
                continue
        return products

    # ---------- BS4 generic extraction ----------
    def _extract_via_bs4(self, content, current_url, domain):
        soup = BeautifulSoup(content, 'lxml')
        products = []
        ali_selectors = [
            re.compile(r'product|item|card|grid-item|list-item|product-item|product-snippet', re.IGNORECASE)
        ]
        product_cards = []
        for sel in ali_selectors:
            cards = soup.find_all(class_=sel)
            if cards:
                product_cards = cards
                break
        if not product_cards:
            product_cards = soup.find_all('a', href=True)

        for card in product_cards:
            try:
                link_tag = card if card.name == 'a' else card.find('a', href=True)
                if not link_tag:
                    continue
                product_url = urljoin(current_url, link_tag['href'])
                if product_url == current_url:
                    continue

                title = ""
                title_el = card.find(class_=re.compile(r'title|name|product-title|item-title', re.IGNORECASE))
                if title_el:
                    title = title_el.get_text(strip=True)
                if not title or title.lower() == 'placeholder':
                    heading = card.find(['h1', 'h2', 'h3', 'h4', 'h5', 'h6'])
                    if heading:
                        title = heading.get_text(strip=True)
                if not title or title.lower() == 'placeholder':
                    title = link_tag.get('title', '') or link_tag.get_text(strip=True)
                if not title or len(title) < 3:
                    continue
                if title.lower().strip() in self.validator.JUNK_TITLES:
                    continue

                price_texts = []
                for price_el in card.find_all(class_=re.compile(r'price|current-price|sale-price', re.IGNORECASE)):
                    price_texts.append(price_el.get_text(strip=True))
                price_texts.append(card.get_text(separator=' ', strip=True))
                price_str = self.price_detector.extract_best_price(price_texts, title)
                if not price_str:
                    continue

                image_url = self._extract_image_bs4(card, current_url)
                if not image_url:
                    continue

                if not self.validator.is_valid_product(title, price_str, image_url):
                    continue

                if self.dedup.is_duplicate(product_url, title, price_str, image_url):
                    continue

                stock = self._extract_stock_bs4(card)
                products.append({
                    'title': title,
                    'price': price_str,
                    'image_url': image_url,
                    'product_url': product_url,
                    'source_domain': domain,
                    'category': 'General',
                    'file_type': 'image/jpeg',
                    'stock_status': stock
                })
            except Exception as e:
                logger.debug(f"BS4 card error: {e}")
                continue
        return products

    def _extract_json_ld_products(self, html_content, domain):
        soup = BeautifulSoup(html_content, 'lxml')
        products = []
        for script in soup.find_all('script', type='application/ld+json'):
            try:
                data = json.loads(script.string)
                if isinstance(data, dict) and data.get('@type') == 'Product':
                    title = data.get('name', '')
                    image_url = data.get('image', '')
                    if isinstance(image_url, list):
                        image_url = image_url[0] if image_url else ''
                    price_str = None
                    offers = data.get('offers', {})
                    if isinstance(offers, list):
                        offers = offers[0] if offers else {}
                    if isinstance(offers, dict):
                        price_str = offers.get('price', '')
                    product_url = data.get('url', '')
                    if title and price_str and image_url:
                        if self.validator.is_valid_product(title, price_str, image_url):
                            if not self.dedup.is_duplicate(product_url, title, price_str, image_url):
                                products.append({
                                    'title': title,
                                    'price': price_str,
                                    'image_url': image_url,
                                    'product_url': product_url,
                                    'source_domain': domain,
                                    'category': 'General',
                                    'file_type': 'image/jpeg',
                                    'stock_status': 'Unknown'
                                })
            except:
                continue
        return products

    # ---------- DrissionPage live DOM (fallback) ----------
    def _extract_via_drission(self, current_url, domain):
        products = []
        card_selectors = [
            'css:.product', 'css:.product-card', 'css:.product-item',
            'css:.card', 'css:.grid-item', 'css:.item',
            'css:[class*="product"]', 'css:[class*="card"]',
        ]
        cards = []
        for sel in card_selectors:
            try:
                found = self.page.eles(sel, timeout=2)
                if found and len(found) > 2:
                    cards = found
                    break
            except:
                continue
        if not cards:
            return products
        for card in cards:
            try:
                link_el = card.ele('tag:a', timeout=0.5)
                if not link_el:
                    continue
                href = link_el.attr('href')
                if not href:
                    continue
                product_url = urljoin(current_url, href)
                if product_url == current_url:
                    continue
                title = ""
                for tag in ['h1','h2','h3','h4','h5','h6']:
                    heading = card.ele(f'tag:{tag}', timeout=0.3)
                    if heading:
                        title = heading.text.strip()
                        break
                if not title:
                    title = link_el.text.strip()
                if not title or len(title) < 3:
                    continue
                if title.lower().strip() in self.validator.JUNK_TITLES:
                    continue
                price_texts = []
                try:
                    price_els = card.eles('css:[class*="price"]', timeout=0.5)
                    for pe in price_els:
                        price_texts.append(pe.text.strip())
                except:
                    pass
                price_texts.append(card.text)
                price_str = self.price_detector.extract_best_price(price_texts, title)
                if not price_str:
                    continue
                image_url = self._extract_image_drission(card, current_url)
                if not image_url:
                    continue
                if not self.validator.is_valid_product(title, price_str, image_url):
                    continue
                if self.dedup.is_duplicate(product_url, title, price_str, image_url):
                    continue
                stock_status = self._extract_stock_drission(card)
                products.append({
                    'title': title,
                    'price': price_str,
                    'image_url': image_url,
                    'product_url': product_url,
                    'source_domain': domain,
                    'category': 'General',
                    'file_type': 'image/jpeg',
                    'stock_status': stock_status
                })
            except Exception as e:
                logger.debug(f"Drission card error: {e}")
                continue
        return products

    # ---------- image / stock helpers ----------
    def _extract_image_drission(self, card, base_url):
        try:
            imgs = card.eles('tag:img', timeout=0.5)
            for img in imgs:
                src = img.attr('currentSrc') or img.attr('src') or img.attr('data-src') or img.attr('data-original') or img.attr('data-lazy-src')
                if src and not src.startswith('data:') and len(src) > 10:
                    return urljoin(base_url, src)
                srcset = img.attr('srcset') or img.attr('data-srcset')
                if srcset:
                    first = srcset.split(',')[0].split(' ')[0].strip()
                    if first and not first.startswith('data:'):
                        return urljoin(base_url, first)
        except:
            pass
        try:
            all_els = card.eles('css:*', timeout=0.3)
            for el in all_els[:20]:
                style = el.attr('style') or ''
                if 'background-image' in style.lower():
                    m = re.search(r"url\(['\"]?([^'\")\s]+)['\"]?\)", style)
                    if m and not m.group(1).startswith('data:'):
                        return urljoin(base_url, m.group(1))
                bg = el.attr('data-background') or el.attr('data-bg') or el.attr('data-image')
                if bg and not bg.startswith('data:'):
                    return urljoin(base_url, bg)
        except:
            pass
        return ""

    def _extract_stock_drission(self, card):
        out_of_stock = ['out of stock', 'نفذت الكمية', 'غير متوفر', 'sold out']
        in_stock = ['in stock', 'متوفر', 'add to cart', 'أضف إلى السلة']
        try:
            text = card.text.lower()
            for kw in out_of_stock:
                if kw in text:
                    return "Out of Stock"
            for kw in in_stock:
                if kw in text:
                    return "In Stock"
        except:
            pass
        return "Unknown"

    def _extract_image_bs4(self, card, base_url):
        for img in card.find_all('img'):
            src = (img.get('data-src') or img.get('data-original') or
                   img.get('data-lazy-src') or img.get('data-lazy') or
                   img.get('srcset') or img.get('src'))
            if src:
                src = src.split(',')[0].split(' ')[0].strip()
                if src and not src.startswith('data:'):
                    return self._fix_image_url(urljoin(base_url, src))
        for source in card.find_all('source'):
            srcset = source.get('srcset') or source.get('data-srcset')
            if srcset:
                first = srcset.split(',')[0].split(' ')[0].strip()
                if first and not first.startswith('data:'):
                    return self._fix_image_url(urljoin(base_url, first))
        for el in [card] + card.find_all(style=re.compile(r'background-image', re.IGNORECASE)):
            style = el.get('style', '')
            if 'background-image' in style.lower():
                m = re.search(r"url\(['\"]?([^'\")\s]+)['\"]?\)", style)
                if m and not m.group(1).startswith('data:'):
                    return self._fix_image_url(urljoin(base_url, m.group(1)))
        for el in [card] + card.find_all(True):
            bg = el.get('data-background') or el.get('data-bg') or el.get('data-image')
            if bg and not bg.startswith('data:'):
                return self._fix_image_url(urljoin(base_url, bg))
        return ""

    def _extract_stock_bs4(self, card):
        out_of_stock = ['out of stock', 'sold out', 'نفذت الكمية', 'غير متوفر']
        in_stock = ['in stock', 'متوفر', 'add to cart', 'أضف إلى السلة']
        text = card.get_text(separator=' ', strip=True).lower()
        for kw in out_of_stock:
            if kw in text:
                return "Out of Stock"
        for kw in in_stock:
            if kw in text:
                return "In Stock"
        return "Unknown"

    def _fix_image_url(self, url):
        if not url:
            return ""
        url = url.strip()
        if url.startswith('//'):
            url = 'https:' + url
        url = re.sub(r'_\d+x\d+\.(jpg|jpeg|png|webp)', r'.\1', url)
        url = re.sub(r'_Q\d+\.(jpg|jpeg|png|webp)', r'.\1', url)
        return url

    # ---------- auto scroll / pagination ----------
    def auto_scroll_and_extract(self, save_callback):
        if not self.page:
            raise ValueError("Browser is not open.")
        self._scroll_to_bottom()
        products = self.extract_current_page(scroll_first=False)
        if products:
            save_callback(products)
        return {"scrolls_done": 0, "total_products": len(products)}

    def _wait_for_page_change(self, prev_url, timeout=15):
        start = time.time()
        while time.time() - start < timeout:
            try:
                new_url = self.page.url
                if new_url != prev_url:
                    try:
                        self.page.wait.doc_loaded(timeout=10)
                    except:
                        pass
                    time.sleep(1)
                    return True, new_url
                count = self.page.run_js(
                    'return document.querySelectorAll("[class*=product],[class*=card],[class*=item]").length'
                )
                if count and count != self._prev_product_count:
                    self._prev_product_count = count
                    return True, new_url
            except:
                pass
            time.sleep(0.5)
        return False, prev_url

    def auto_extract_all(self, save_callback, max_pages=None):
        if not self.page:
            raise ValueError("Browser is not open.")
        self.stop_requested = False
        total_products = 0
        pages_scraped = 0
        prev_url = self.page.url
        self._prev_product_count = 0

        while not self.stop_requested:
            self.page.run_js('window.scrollTo(0, 0)')
            time.sleep(0.5)
            products = self.extract_current_page()
            if products:
                save_callback(products)
                total_products += len(products)
            pages_scraped += 1
            logger.info(f"Page {pages_scraped}: {len(products)} products")

            if not self._click_next_page():
                break

            page_changed, new_url = self._wait_for_page_change(prev_url, timeout=15)
            if page_changed:
                prev_url = new_url if new_url else self.page.url
                self._prev_product_count = int(self.page.run_js(
                    'return document.querySelectorAll("[class*=product],[class*=card],[class*=item]").length'
                ) or 0)
            else:
                logger.info("Page didn't change. Stopping.")
                break

            if max_pages and pages_scraped >= max_pages:
                logger.info(f"Reached max_pages limit ({max_pages}).")
                break

        return {"pages_scraped": pages_scraped, "total_products": total_products}

    def _click_next_page(self):
        try:
            current_url = self.page.url
        except:
            current_url = ''
        js_click = """
        function asyncClick(el, retVal) {
            setTimeout(function() { el.click(); }, 100);
            return retVal;
        }
        var el = document.querySelector('a[rel="next"]');
        if (el) { return asyncClick(el, 'rel-next'); }
        var selectors = [
            '.next > a', 'li.next > a', 'a.next', '.next a',
            '.pagination-next a', '.pagination-next',
            'a.next-page', '.page-next a',
            '[class*="next"] a', 'a[class*="next"]', 'button[class*="next"]',
            '[aria-label="Next"]', '[aria-label="Next page"]',
            '[title="Next"]', '.s-pagination-next', 'li.a-last > a'
        ];
        for (var i = 0; i < selectors.length; i++) {
            el = document.querySelector(selectors[i]);
            if (el && el.offsetParent !== null) {
                return asyncClick(el, 'css:' + selectors[i]);
            }
        }
        var nextTexts = ['Next', 'next', 'NEXT', 'التالي', 'التالية', 'الصفحة التالية'];
        var links = document.querySelectorAll('a, button, span[role="button"]');
        for (var j = 0; j < links.length; j++) {
            var txt = links[j].textContent.trim();
            for (var k = 0; k < nextTexts.length; k++) {
                if (txt === nextTexts[k] || txt === nextTexts[k] + ' »' || txt === nextTexts[k] + ' ›') {
                    if (links[j].offsetParent !== null) {
                        return asyncClick(links[j], 'text:' + txt);
                    }
                }
            }
        }
        var arrowTexts = ['›', '»', '→', '>>'];
        for (var m = 0; m < links.length; m++) {
            var arrowTxt = links[m].textContent.trim();
            for (var n = 0; n < arrowTexts.length; n++) {
                if (arrowTxt === arrowTexts[n]) {
                    if (links[m].offsetParent !== null) {
                        return asyncClick(links[m], 'arrow:' + arrowTxt);
                    }
                }
            }
        }
        return '';
        """
        try:
            result = self.page.run_js(js_click)
            if result:
                logger.info(f"Clicked Next via JS: {result}")
                return True
        except Exception as e:
            logger.debug(f"JS click failed: {e}")
        try:
            html = self.page.html
            soup = BeautifulSoup(html, 'lxml')
            active = None
            for cls_kw in ('active', 'current', 'selected'):
                active = soup.find(class_=re.compile(cls_kw, re.IGNORECASE))
                if active:
                    break
            if active:
                try:
                    current_num = int(active.get_text(strip=True))
                    next_num = current_num + 1
                    for a in soup.find_all('a', href=True):
                        if a.get_text(strip=True) == str(next_num):
                            href = a['href']
                            next_url = urljoin(current_url, href)
                            self.page.get(next_url)
                            logger.info(f"Navigated to page {next_num}")
                            return True
                except:
                    pass
            import re as re_mod
            page_match = re_mod.search(r'[?&]page=(\d+)', current_url)
            if page_match:
                current_num = int(page_match.group(1))
                next_url = current_url.replace(f'page={current_num}', f'page={current_num + 1}')
                self.page.get(next_url)
                return True
            page_match = re_mod.search(r'/page/(\d+)', current_url)
            if page_match:
                current_num = int(page_match.group(1))
                next_url = current_url.replace(f'/page/{current_num}', f'/page/{current_num + 1}')
                self.page.get(next_url)
                return True
        except Exception as e:
            logger.debug(f"Page number navigation failed: {e}")
        return False

    def close_browser(self):
        if self.page:
            try:
                self.page.quit()
            except:
                pass
            self.page = None

if __name__ == "__main__":
    scraper = SmartScraper()
    scraper.start_browser("https://webscraper.io/test-sites/e-commerce/allinone")
    time.sleep(3)
    res = scraper.extract_current_page()
    scraper.close_browser()
    for r in res[:3]:
        print(r)