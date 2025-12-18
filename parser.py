#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Парсер для сайта bouchrafilalilahlou.com
Скачивает HTML страницы и собирает данные в CSV
"""

import os
import re
import json
import csv
import time
import requests
import shutil
from bs4 import BeautifulSoup
from urllib.parse import urlparse, urljoin, unquote
from pathlib import Path
import hashlib

# Selenium импорты (опционально)
try:
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from webdriver_manager.chrome import ChromeDriverManager
    SELENIUM_AVAILABLE = True
except ImportError:
    SELENIUM_AVAILABLE = False
    print("⚠ Selenium не установлен. Установите: pip install selenium webdriver-manager")


class BouchraParser:
    def __init__(self, output_dir="downloaded_pages", use_selenium=True):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(exist_ok=True)
        self.use_selenium = use_selenium and SELENIUM_AVAILABLE
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate, br',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
        })
        self.delay = 2  # Задержка между запросами в секундах
        self.driver = None
        
        if self.use_selenium:
            self._init_selenium()
    
    def _init_selenium(self):
        """Инициализирует Selenium WebDriver"""
        try:
            chrome_options = Options()
            chrome_options.add_argument('--headless')  # Запуск в фоновом режиме
            chrome_options.add_argument('--no-sandbox')
            chrome_options.add_argument('--disable-dev-shm-usage')
            chrome_options.add_argument('--disable-blink-features=AutomationControlled')
            chrome_options.add_argument('--disable-gpu')
            chrome_options.add_argument('--window-size=1920,1080')
            chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
            chrome_options.add_experimental_option('useAutomationExtension', False)
            chrome_options.add_argument('user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')
            
            # Увеличиваем таймауты
            chrome_options.add_argument('--page-load-strategy=eager')  # Не ждем полной загрузки
            
            # Используем webdriver-manager для автоматической установки драйвера
            service = Service(ChromeDriverManager().install())
            self.driver = webdriver.Chrome(service=service, options=chrome_options)
            
            # Устанавливаем таймауты
            self.driver.set_page_load_timeout(120)  # 2 минуты на загрузку страницы
            self.driver.implicitly_wait(10)  # 10 секунд на поиск элементов
            
            print("✓ Selenium WebDriver инициализирован")
        except Exception as e:
            print(f"⚠ Ошибка инициализации Selenium: {e}")
            print("  Продолжаем без Selenium...")
            self.use_selenium = False
            self.driver = None
    
    def __del__(self):
        """Закрываем драйвер при удалении объекта"""
        if self.driver:
            try:
                self.driver.quit()
            except:
                pass
    
    def get_html_with_selenium(self, url, retries=2):
        """Получает HTML страницы через Selenium с полным рендерингом JavaScript"""
        if not self.driver:
            return None
        
        for attempt in range(retries + 1):
            try:
                if attempt > 0:
                    print(f"  [Selenium] Повторная попытка {attempt}/{retries}...")
                else:
                    print(f"  [Selenium] Загрузка страницы...")
                
                # Пробуем загрузить страницу
                try:
                    self.driver.get(url)
                except Exception as timeout_error:
                    # Если таймаут, но страница частично загружена, продолжаем
                    if "timeout" in str(timeout_error).lower():
                        print(f"  [Selenium] Таймаут загрузки, но продолжаем...")
                    else:
                        raise
                
                # Ждем загрузки контента (до 10 секунд)
                try:
                    WebDriverWait(self.driver, 10).until(
                        EC.presence_of_element_located((By.TAG_NAME, "body"))
                    )
                except:
                    pass  # Продолжаем даже если таймаут
                
                # Дополнительная задержка для загрузки динамического контента
                time.sleep(3)
                
                # Получаем полностью отрендеренный HTML
                html_text = self.driver.page_source
                
                # Проверяем, что HTML не пустой
                if html_text and len(html_text) > 1000:
                    return html_text
                else:
                    if attempt < retries:
                        print(f"  [Selenium] HTML слишком короткий, повторяем...")
                        time.sleep(2)
                        continue
                    else:
                        return html_text  # Возвращаем даже если короткий
                        
            except Exception as e:
                if attempt < retries:
                    print(f"  [Selenium] Ошибка (попытка {attempt + 1}/{retries + 1}): {str(e)[:100]}")
                    time.sleep(3)  # Ждем перед повтором
                    continue
                else:
                    print(f"  ⚠ Ошибка Selenium после {retries + 1} попыток: {str(e)[:200]}")
                    return None
        
        return None
        
    def download_resource(self, resource_url, save_dir, downloaded_urls=None):
        """Скачивает ресурс (изображение, CSS, JS) и сохраняет в папку"""
        try:
            # Нормализуем URL
            original_url = resource_url
            if resource_url.startswith('//'):
                resource_url = 'https:' + resource_url
            elif resource_url.startswith('/'):
                resource_url = 'https://bouchrafilalilahlou.com' + resource_url
            elif not resource_url.startswith('http'):
                resource_url = 'https://bouchrafilalilahlou.com/' + resource_url.lstrip('/')
            
            # ФИЛЬТРАЦИЯ: Пропускаем внешние домены (виджеты, аналитика и т.д.)
            parsed = urlparse(resource_url)
            domain = parsed.netloc.lower()
            
            # Список внешних доменов, которые нужно пропустить
            external_domains = [
                'widgetic.com', 'zoko.io', 'cloudianseo.com', 'google.com', 
                'googleapis.com', 'gstatic.com', 'facebook.com', 'facebook.net',
                'analytics', 'tracking', 'pixel', 'adservice', 'doubleclick',
                'googletagmanager.com', 'googlesyndication.com', 'amazon-adsystem.com'
            ]
            
            # Пропускаем внешние домены
            if any(ext_domain in domain for ext_domain in external_domains):
                return None
            
            # Скачиваем только ресурсы с основного домена или cdn/shop
            if 'bouchrafilalilahlou.com' not in domain and 'cdn/shop' not in resource_url.lower():
                return None
            
            # Проверяем, не скачивали ли мы уже этот URL
            if downloaded_urls is not None and resource_url in downloaded_urls:
                return downloaded_urls[resource_url]
            
            # Убираем параметры для получения базового URL (для сравнения)
            path = unquote(parsed.path)
            
            # Получаем имя файла
            filename = os.path.basename(path)
            if not filename or '.' not in filename:
                # Если нет имени файла, создаем из хеша URL
                url_hash = hashlib.md5(resource_url.encode()).hexdigest()[:8]
                # Определяем расширение из Content-Type или по умолчанию
                ext = '.jpg'  # по умолчанию
                if '.css' in resource_url.lower():
                    ext = '.css'
                elif '.js' in resource_url.lower():
                    ext = '.js'
                elif '.png' in resource_url.lower():
                    ext = '.png'
                elif '.webp' in resource_url.lower():
                    ext = '.webp'
                filename = f"{url_hash}{ext}"
            
            # Очищаем имя файла от недопустимых символов
            filename = re.sub(r'[<>:"|?*]', '_', filename)
            
            filepath = save_dir / filename
            
            # Если файл уже существует, возвращаем его
            if filepath.exists():
                local_path = filepath.relative_to(self.output_dir)
                if downloaded_urls is not None:
                    downloaded_urls[resource_url] = local_path
                return local_path
            
            # Скачиваем ресурс с меньшим таймаутом
            response = self.session.get(resource_url, timeout=10, stream=True)
            response.raise_for_status()
            
            # Сохраняем файл
            with open(filepath, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
            
            local_path = filepath.relative_to(self.output_dir)
            if downloaded_urls is not None:
                downloaded_urls[resource_url] = local_path
            
            # Уменьшенная задержка между ресурсами
            time.sleep(0.1)  # Было 0.5, стало 0.1
            return local_path
            
        except Exception as e:
            # Не выводим ошибки для внешних ресурсов (они и так пропускаются)
            if 'bouchrafilalilahlou.com' in original_url or 'cdn/shop' in original_url.lower():
                # Выводим только для важных ресурсов
                pass  # Можно раскомментировать для отладки: print(f"  ⚠ Ошибка при скачивании ресурса {original_url}: {e}")
            return None
    
    def download_page(self, url):
        """Скачивает HTML страницу и все связанные ресурсы"""
        try:
            print(f"Скачиваю: {url}")
            
            # Пробуем использовать Selenium, если доступен
            if self.use_selenium:
                html_text = self.get_html_with_selenium(url)
                if html_text and len(html_text) > 1000:
                    # Selenium успешно получил контент
                    pass
                else:
                    # Selenium не сработал, пробуем requests
                    print(f"  [Selenium] Контент слишком короткий, пробуем requests...")
                    response = self.session.get(url, timeout=30)
                    response.raise_for_status()
                    html_text = response.text
            else:
                # Используем обычный requests
                response = self.session.get(url, timeout=30)
                response.raise_for_status()
                try:
                    html_text = response.text
                except:
                    try:
                        html_text = response.content.decode('utf-8')
                    except UnicodeDecodeError:
                        html_text = response.content.decode('latin-1', errors='ignore')
            
            # Проверяем размер ответа
            if len(html_text) < 1000:
                print(f"  ⚠ Внимание: Ответ сервера очень короткий ({len(html_text)} символов)")
                if not self.use_selenium:
                    print(f"  Content-Type: {response.headers.get('Content-Type', 'N/A')}")
                    print(f"  Content-Encoding: {response.headers.get('Content-Encoding', 'N/A')}")
                print(f"  Первые 200 символов: {html_text[:200]}")
            
            # Создаем имя файла из URL
            parsed = urlparse(url)
            path_parts = [p for p in parsed.path.split('/') if p]
            if path_parts and path_parts[-1]:
                filename = path_parts[-1] + ".html"
            else:
                filename = "index.html"
            
            filepath = self.output_dir / filename
            files_dir = self.output_dir / (filename.replace('.html', '_files'))
            files_dir.mkdir(exist_ok=True)
            
            # Проверяем, что HTML не пустой
            if not html_text or len(html_text.strip()) < 100:
                print(f"  ⚠ Предупреждение: HTML файл слишком короткий ({len(html_text)} символов)")
                # Показываем первые 500 символов для отладки
                if html_text:
                    print(f"  Первые символы: {html_text[:500]}")
            
            # Парсим HTML
            soup = BeautifulSoup(html_text, 'html.parser')
            
            # Сохраняем исходный HTML ДО обработки (для отладки)
            # Это поможет понять, что именно приходит от сервера
            
            # Находим и скачиваем все ресурсы
            resources_downloaded = 0
            downloaded_urls = {}  # Словарь для отслеживания уже скачанных URL (url -> local_path)
            
            # Отладочная информация
            total_imgs = len(soup.find_all('img'))
            total_links = len(soup.find_all('link'))
            total_scripts = len(soup.find_all('script', src=True))
            
            # Проверяем, есть ли вообще HTML структура
            if not soup.find('html') and not soup.find('body'):
                print(f"  ⚠ Предупреждение: HTML структура не найдена, возможно контент загружается через JavaScript")
            
            # 1. Изображения (img) - ТОЛЬКО изображения продукта из галереи
            # Сначала находим галерею продукта и собираем URL изображений продукта
            media_gallery = soup.find('media-gallery')
            product_image_urls = set()  # Множество для хранения URL изображений продукта
            
            if media_gallery:
                # Собираем все URL изображений продукта из галереи
                # Ищем в ссылках (там обычно оригинальные URL)
                for link in media_gallery.find_all('a', href=True):
                    href = link.get('href')
                    if href and 'cdn/shop/files' in href:
                        # Нормализуем URL
                        if href.startswith('//'):
                            href = 'https:' + href
                        elif href.startswith('/'):
                            href = 'https://bouchrafilalilahlou.com' + href
                        # Очищаем параметры для сравнения
                        clean_url = href.split('?')[0]
                        product_image_urls.add(clean_url)
                
                # Также ищем в img тегах внутри галереи
                for img in media_gallery.find_all('img'):
                    for attr in ['src', 'data-manual-src', 'data-src', 'data-lazy-src']:
                        src = img.get(attr)
                        if src and 'cdn/shop/files' in src:
                            # Нормализуем URL
                            if src.startswith('//'):
                                src = 'https:' + src
                            elif src.startswith('/'):
                                src = 'https://bouchrafilalilahlou.com' + src
                            elif src.startswith('./'):
                                # Это уже локальный путь, пропускаем
                                continue
                            clean_url = src.split('?')[0]
                            product_image_urls.add(clean_url)
            
            # Скачиваем ТОЛЬКО изображения продукта
            for img in soup.find_all('img'):
                # Пропускаем маленькие иконки и логотипы
                img_class = img.get('class', [])
                img_class_str = ' '.join(img_class) if isinstance(img_class, list) else str(img_class)
                if any(skip in img_class_str.lower() for skip in ['icon', 'logo', 'badge', 'avatar', 'favicon']):
                    continue
                
                # Обрабатываем основные атрибуты src
                for attr in ['src', 'data-src', 'data-manual-src', 'data-lazy-src']:
                    src = img.get(attr)
                    if src:
                        # Пропускаем data: и blob: URL
                        if src.startswith('data:') or src.startswith('blob:'):
                            continue
                        
                        # Нормализуем URL для сравнения
                        normalized_src = src
                        if src.startswith('//'):
                            normalized_src = 'https:' + src
                        elif src.startswith('/'):
                            normalized_src = 'https://bouchrafilalilahlou.com' + src
                        elif src.startswith('./'):
                            # Это уже локальный путь, пропускаем
                            continue
                        
                        clean_src = normalized_src.split('?')[0]
                        
                        # Скачиваем ТОЛЬКО если это изображение продукта
                        should_download = False
                        if product_image_urls:
                            # Если нашли галерею, скачиваем только изображения из неё
                            should_download = clean_src in product_image_urls
                        else:
                            # Если галерею не нашли, скачиваем только изображения с cdn/shop/files (изображения продукта)
                            # НО пропускаем маленькие (иконки, логотипы)
                            should_download = ('cdn/shop/files' in normalized_src.lower()) and not any(skip in normalized_src.lower() for skip in ['icon', 'logo', 'badge', 'thumb', 'small'])
                        
                        if should_download:
                            try:
                                local_path = self.download_resource(src, files_dir, downloaded_urls)
                                if local_path:
                                    # Сохраняем оригинальный URL в data-атрибуте
                                    img['data-original-url'] = src
                                    # Заменяем ссылку на локальный путь
                                    img[attr] = f"./{files_dir.name}/{local_path.name}"
                                    resources_downloaded += 1
                            except Exception as e:
                                pass  # Пропускаем ошибки при скачивании
                        break
                
                # Обрабатываем srcset - берем только ОДИН вариант (самый большой) из изображений продукта
                for attr in ['srcset', 'data-manual-srcset', 'data-srcset']:
                    srcset = img.get(attr)
                    if srcset:
                        # Парсим srcset и берем только URL изображений продукта
                        urls_with_sizes = []
                        for item in srcset.split(','):
                            parts = item.strip().split()
                            if parts:
                                url = parts[0]
                                size = 0
                                if len(parts) > 1:
                                    try:
                                        size = int(parts[1].replace('w', '').replace('x', ''))
                                    except:
                                        pass
                                
                                # Пропускаем data: и blob: URL
                                if url.startswith('data:') or url.startswith('blob:'):
                                    continue
                                
                                # Нормализуем URL
                                normalized_url = url
                                if url.startswith('//'):
                                    normalized_url = 'https:' + url
                                elif url.startswith('/'):
                                    normalized_url = 'https://bouchrafilalilahlou.com' + url
                                elif url.startswith('./'):
                                    continue
                                
                                clean_url = normalized_url.split('?')[0]
                                
                                # Добавляем только если это изображение продукта
                                if product_image_urls:
                                    if clean_url in product_image_urls:
                                        urls_with_sizes.append((url, size))
                                elif 'cdn/shop/files' in normalized_url.lower() and not any(skip in normalized_url.lower() for skip in ['icon', 'logo', 'badge', 'thumb', 'small']):
                                    urls_with_sizes.append((url, size))
                        
                        # Берем только ОДИН URL с наибольшим размером (чтобы не дублировать)
                        if urls_with_sizes:
                            urls_with_sizes.sort(key=lambda x: x[1], reverse=True)
                            best_url = urls_with_sizes[0][0]
                            
                            # Скачиваем только этот один вариант
                            try:
                                local_path = self.download_resource(best_url, files_dir, downloaded_urls)
                                if local_path:
                                    # Заменяем srcset на один URL
                                    new_url = f"./{files_dir.name}/{local_path.name}"
                                    img[attr] = new_url
                                    resources_downloaded += 1
                            except:
                                pass
            
            # 1.5. Изображения внутри noscript тегов - ТОЛЬКО изображения продукта
            for noscript in soup.find_all('noscript'):
                for img in noscript.find_all('img'):
                    for attr in ['src', 'data-src', 'data-manual-src']:
                        src = img.get(attr)
                        if src:
                            if src.startswith('data:') or src.startswith('blob:'):
                                continue
                            
                            # Нормализуем URL
                            normalized_src = src
                            if src.startswith('//'):
                                normalized_src = 'https:' + src
                            elif src.startswith('/'):
                                normalized_src = 'https://bouchrafilalilahlou.com' + src
                            elif src.startswith('./'):
                                continue
                            
                            clean_src = normalized_src.split('?')[0]
                            
                            # Скачиваем ТОЛЬКО если это изображение продукта
                            should_download = False
                            if product_image_urls:
                                should_download = clean_src in product_image_urls
                            elif 'cdn/shop/files' in normalized_src.lower() and not any(skip in normalized_src.lower() for skip in ['icon', 'logo', 'badge', 'thumb', 'small']):
                                should_download = True
                            
                            if should_download:
                                local_path = self.download_resource(src, files_dir, downloaded_urls)
                                if local_path:
                                    # Сохраняем оригинальный URL
                                    img['data-original-url'] = src
                                    img[attr] = f"./{files_dir.name}/{local_path.name}"
                                    resources_downloaded += 1
                            break
                    
                    # Обрабатываем srcset в noscript
                    srcset = img.get('srcset')
                    if srcset:
                        new_srcset_parts = []
                        for item in srcset.split(','):
                            parts = item.strip().split()
                            if parts:
                                url = parts[0]
                                size_info = ' '.join(parts[1:]) if len(parts) > 1 else ''
                                if url.startswith('data:') or url.startswith('blob:'):
                                    new_srcset_parts.append(item.strip())
                                    continue
                                if url.startswith('http://') or url.startswith('https://') or url.startswith('//') or (url.startswith('/') and not url.startswith('//')):
                                    if ('bouchrafilalilahlou.com' in url or 'cdn/shop' in url.lower()) or (url.startswith('/') and 'cdn' in url.lower()):
                                        local_path = self.download_resource(url, files_dir, downloaded_urls)
                                        if local_path:
                                            new_url = f"./{files_dir.name}/{local_path.name}"
                                            if size_info:
                                                new_srcset_parts.append(f"{new_url} {size_info}")
                                            else:
                                                new_srcset_parts.append(new_url)
                                            resources_downloaded += 1
                                        else:
                                            new_srcset_parts.append(item.strip())
                                    else:
                                        new_srcset_parts.append(item.strip())
                                else:
                                    new_srcset_parts.append(item.strip())
                        if new_srcset_parts:
                            img['srcset'] = ', '.join(new_srcset_parts)
            
            # 2. CSS файлы - ПРОПУСКАЕМ (не нужны для парсинга, только замедляют)
            # Можно оставить, если нужна полная копия страницы, но для парсинга не требуется
            # for link in soup.find_all('link', rel='stylesheet'):
            #     ...
            
            # 3. JavaScript файлы - ПРОПУСКАЕМ (не нужны для парсинга, только замедляют)
            # for script in soup.find_all('script', src=True):
            #     ...
            
            # 4. Другие ресурсы (favicon, etc) - ПРОПУСКАЕМ (не нужны)
            # for link in soup.find_all('link', href=True):
            #     ...
            
            # 5. Дополнительный поиск: ПРОПУСКАЕМ (CSS ресурсы не нужны для парсинга)
            # html_text = str(soup)
            # ...
            
            # Сохраняем обновленный HTML
            # Если html_text пустой, сохраняем исходный response.text
            if not html_text or len(html_text.strip()) < 100:
                html_text = response.text  # Используем исходный текст от requests
            
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(html_text)
            
            # Отладочная информация
            if resources_downloaded == 0:
                print(f"  ⚠ Найдено: {total_imgs} img, {total_links} link, {total_scripts} script, но ресурсы не скачаны")
            
            print(f"Сохранено: {filepath} (+ {resources_downloaded} ресурсов в {files_dir.name})")
            time.sleep(0.5)  # Уменьшенная задержка между страницами (было self.delay, обычно 1-2 секунды)
            return filepath
            
        except Exception as e:
            print(f"Ошибка при скачивании {url}: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def extract_json_ld(self, soup):
        """Извлекает JSON-LD данные о продукте"""
        json_ld_data = {}
        
        # Ищем все script теги с type="application/ld+json"
        scripts = soup.find_all('script', type='application/ld+json')
        
        for script in scripts:
            try:
                data = json.loads(script.string)
                if isinstance(data, dict):
                    # Ищем Product или ProductGroup
                    if data.get('@type') in ['Product', 'ProductGroup']:
                        json_ld_data = data
                        break
            except:
                continue
        
        return json_ld_data
    
    def extract_meta_tags(self, soup):
        """Извлекает мета-теги"""
        meta = {}
        
        # Open Graph теги
        og_title = soup.find('meta', property='og:title')
        if og_title:
            meta['title'] = og_title.get('content', '')
        
        og_description = soup.find('meta', property='og:description')
        if og_description:
            meta['description'] = og_description.get('content', '')
        
        og_image = soup.find('meta', property='og:image')
        if og_image:
            meta['image'] = og_image.get('content', '')
        
        # Canonical URL
        canonical = soup.find('link', rel='canonical')
        if canonical:
            meta['canonical'] = canonical.get('href', '')
        
        return meta
    
    def extract_shopify_analytics(self, soup):
        """Извлекает данные из window.ShopifyAnalytics"""
        analytics_data = {}
        
        scripts = soup.find_all('script')
        for script in scripts:
            if script.string and 'ShopifyAnalytics' in script.string:
                # Ищем product данные
                match = re.search(r'"product":\s*\{[^}]+\}', script.string)
                if match:
                    try:
                        # Извлекаем JSON из строки
                        json_str = '{' + match.group(0) + '}'
                        data = json.loads(json_str)
                        if 'product' in data:
                            analytics_data = data['product']
                    except:
                        pass
        
        return analytics_data
    
    def extract_images(self, soup, page_type=None):
        """Извлекает изображения продукта - минимум 3 разных изображения"""
        images = []
        seen_bases = set()
        
        def get_base_filename(url):
            """Извлекает базовое имя файла без суффиксов _small, _thumb и т.д."""
            if not url:
                return None
            # Получаем имя файла из URL
            filename = url.split('/')[-1].split('?')[0]
            # Убираем суффиксы _small, _thumb, _mini и т.д.
            base_name = filename
            for suffix in ['_small', '_thumb', '_thumbnail', '_mini', '_tiny', '_preview']:
                if base_name.lower().endswith(suffix + '.jpg'):
                    base_name = base_name[:-len(suffix + '.jpg')] + '.jpg'
                elif base_name.lower().endswith(suffix + '.jpeg'):
                    base_name = base_name[:-len(suffix + '.jpeg')] + '.jpeg'
                elif base_name.lower().endswith(suffix + '.png'):
                    base_name = base_name[:-len(suffix + '.png')] + '.png'
                elif base_name.lower().endswith(suffix + '.webp'):
                    base_name = base_name[:-len(suffix + '.webp')] + '.webp'
            return base_name.lower()
        
        def normalize_url_for_comparison(url):
            """Нормализует URL для сравнения - убирает протокол и параметры, но сохраняет имя файла"""
            if not url:
                return None
            # Преобразуем относительные URL в абсолютные
            if url.startswith('//'):
                url = 'https:' + url
            elif url.startswith('/'):
                url = 'https://bouchrafilalilahlou.com' + url
            elif not url.startswith('http'):
                url = 'https://bouchrafilalilahlou.com/' + url.lstrip('/')
            
            # Нормализуем протокол (http -> https для сравнения)
            if url.startswith('http://'):
                url = 'https://' + url[7:]
            
            # Очищаем параметры для получения базового URL
            base_url = url.split('?')[0]
            # ВАЖНО: НЕ убираем параметры из пути, так как разные изображения могут иметь разные имена файлов
            # Например: IMG_7656-3.jpg и IMG_7657-4.jpg - это РАЗНЫЕ изображения
            return base_url
        
        def normalize_url_for_storage(url):
            """Нормализует URL для хранения - всегда https, без параметров"""
            if not url:
                return None
            # Преобразуем относительные URL в абсолютные
            if url.startswith('//'):
                url = 'https:' + url
            elif url.startswith('/'):
                url = 'https://bouchrafilalilahlou.com' + url
            elif not url.startswith('http'):
                url = 'https://bouchrafilalilahlou.com/' + url.lstrip('/')
            
            # Всегда используем https
            if url.startswith('http://'):
                url = 'https://' + url[7:]
            
            # Очищаем параметры
            base_url = url.split('?')[0]
            return base_url
        
        def add_image(url):
            """Добавляет изображение, если его еще нет (по базовому пути)"""
            if not url:
                return
            base = normalize_url_for_comparison(url)
            # Принимаем изображения из cdn/shop (и files, и products)
            if base and 'cdn/shop' in base:
                # Пропускаем только явные иконки и логотипы
                if any(skip in base.lower() for skip in ['icon', 'logo', 'badge', 'avatar', 'favicon']):
                    return
                
                # Пропускаем маленькие версии изображений (_small, _thumb и т.д.)
                filename = base.split('/')[-1].lower()
                if any(suffix in filename for suffix in ['_small.', '_thumb.', '_thumbnail.', '_mini.', '_tiny.', '_preview.']):
                    # Это маленькая версия - проверяем, есть ли уже полная версия
                    base_filename = get_base_filename(base)
                    # Ищем полную версию в уже добавленных изображениях
                    for existing_img in images:
                        existing_base = normalize_url_for_comparison(existing_img)
                        if existing_base and get_base_filename(existing_base) == base_filename:
                            # Полная версия уже есть, пропускаем маленькую
                            return
                
                # Проверяем дубликаты по базовому имени файла (без суффиксов)
                base_filename = get_base_filename(base)
                for existing_img in images:
                    existing_base = normalize_url_for_comparison(existing_img)
                    if existing_base and get_base_filename(existing_base) == base_filename:
                        # Это дубликат (например, IMG_7658_1.jpg и IMG_7658_1_small.jpg)
                        # Оставляем полную версию, пропускаем маленькую
                        if '_small' in filename or '_thumb' in filename or '_mini' in filename:
                            return
                        # Если текущий URL - полная версия, а существующий - маленькая, заменяем
                        existing_filename = existing_base.split('/')[-1].lower()
                        if '_small' in existing_filename or '_thumb' in existing_filename or '_mini' in existing_filename:
                            # Заменяем маленькую версию на полную
                            images.remove(existing_img)
                            seen_bases.discard(existing_base)
                            break
                
                # Проверяем по полному URL (на случай, если это не дубликат по имени)
                if base not in seen_bases:
                    seen_bases.add(base)
                    # Сохраняем нормализованный URL для использования
                    clean_url = normalize_url_for_storage(url)
                    images.append(clean_url)
        
        # Метод 0: ПРИОРИТЕТ - ищем ТОЛЬКО в media-gallery (галерея продукта)
        # Это самый надежный источник - здесь ТОЛЬКО изображения продукта, без мусора
        media_gallery = soup.find('media-gallery')
        if media_gallery:
            # Ищем все ссылки в слайдах - там оригинальные URL изображений продукта
            slide_links = media_gallery.find_all('a', href=True, class_=re.compile(r'show-gallery|thumbnail', re.I))
            for link in slide_links:
                href = link.get('href')
                if href:
                    # Нормализуем URL (// -> https://)
                    if href.startswith('//'):
                        href = 'https:' + href
                    elif href.startswith('/'):
                        href = 'https://bouchrafilalilahlou.com' + href
                    
                    if 'cdn/shop/files' in href or 'cdn/shop/products' in href:
                        # Очищаем параметры
                        clean_url = href.split('?')[0]
                        add_image(clean_url)
                        if len(images) >= 5:
                            break
            
            # Если не нашли через ссылки, ищем в слайдах
            if len(images) < 5:
                slides = media_gallery.find_all(['div', 'li'], class_=re.compile(r'slider__item', re.I))
                for slide in slides:
                    link = slide.find('a', href=True)
                    if link:
                        href = link.get('href')
                        if href:
                            # Нормализуем URL
                            if href.startswith('//'):
                                href = 'https:' + href
                            elif href.startswith('/'):
                                href = 'https://bouchrafilalilahlou.com' + href
                            
                            if 'cdn/shop/files' in href or 'cdn/shop/products' in href:
                                clean_url = href.split('?')[0]
                                add_image(clean_url)
                                if len(images) >= 5:
                                    break
            
            # Также ищем img теги внутри галереи (на случай, если ссылок нет)
            # НО пропускаем превью видео (они находятся в deferred-media с product-media--video)
            if len(images) < 5:
                for img in media_gallery.find_all('img'):
                    # Пропускаем миниатюры
                    img_class = img.get('class', [])
                    img_class_str = ' '.join(img_class) if isinstance(img_class, list) else str(img_class)
                    if 'thumb' in img_class_str.lower() and 'gallery-viewer__thumb' not in img_class_str:
                        continue
                    
                    # Пропускаем превью видео - они находятся в deferred-media с product-media--video
                    parent_deferred = img.find_parent('deferred-media', class_=re.compile(r'product-media--video', re.I))
                    if parent_deferred:
                        # Это превью видео, пропускаем
                        continue
                    
                    # Проверяем, не является ли это постером видео
                    parent_media = img.find_parent(class_=re.compile(r'product-media--video', re.I))
                    if parent_media:
                        # Это превью видео, пропускаем
                        continue
                    
                    # Проверяем data-original-url (сохраненный оригинальный URL)
                    original_url = img.get('data-original-url')
                    if original_url:
                        add_image(original_url)
                        if len(images) >= 5:
                            break
                    
                    # Ищем в href родительской ссылки
                    parent_link = img.find_parent('a', href=True)
                    if parent_link:
                        href = parent_link.get('href')
                        if href and ('cdn/shop/files' in href or 'cdn/shop/products' in href):
                            if href.startswith('//'):
                                href = 'https:' + href
                            elif href.startswith('/'):
                                href = 'https://bouchrafilalilahlou.com' + href
                            clean_url = href.split('?')[0]
                            add_image(clean_url)
                            if len(images) >= 5:
                                break
                    
                    # Если это локальный путь, ищем оригинальный URL
                    for attr in ['src', 'data-manual-src', 'data-src']:
                        src = img.get(attr)
                        if src:
                            if src.startswith('./') and '_files' in src:
                                # Это локальный путь, ищем оригинальный URL в href родителя
                                if parent_link:
                                    href = parent_link.get('href')
                                    if href and ('cdn/shop/files' in href or 'cdn/shop/products' in href):
                                        if href.startswith('//'):
                                            href = 'https:' + href
                                        elif href.startswith('/'):
                                            href = 'https://bouchrafilalilahlou.com' + href
                                        clean_url = href.split('?')[0]
                                        add_image(clean_url)
                                        break
                            elif 'cdn/shop/files' in src or 'cdn/shop/products' in src:
                                add_image(src)
                                if len(images) >= 5:
                                    break
                    if len(images) >= 5:
                        break
            
            # Если нашли изображения в галерее, ВОЗВРАЩАЕМ ТОЛЬКО ИХ (не ищем дальше)
            if len(images) > 0:
                return images[:5]
        
        # Метод 1: Из JSON-LD - берем ВСЕ изображения из списка (только если не нашли в галерее)
        if len(images) == 0:
            json_ld = self.extract_json_ld(soup)
            if json_ld:
                if json_ld.get('@type') == 'Product':
                    # Один продукт - берем все изображения из списка
                    if 'image' in json_ld:
                        img = json_ld['image']
                        if isinstance(img, str):
                            add_image(img)
                        elif isinstance(img, list):
                            # Берем ВСЕ изображения из списка (они должны быть разными)
                            for i in img:
                                if i:  # Проверяем, что не пустое
                                    add_image(i)
                                    if len(images) >= 5:  # Ограничиваем максимум
                                        break
                elif json_ld.get('@type') == 'ProductGroup':
                    # Группа продуктов - собираем изображения из всех вариантов
                    variants = json_ld.get('hasVariant', [])
                    # Сначала берем изображения из основного продукта (если есть)
                    if 'image' in json_ld:
                        img = json_ld['image']
                        if isinstance(img, str):
                            add_image(img)
                        elif isinstance(img, list):
                            for i in img:
                                if i:
                                    add_image(i)
                                    if len(images) >= 5:
                                        break
                    
                    # Затем из вариантов
                    for variant in variants:
                        if 'image' in variant:
                            img = variant['image']
                            if isinstance(img, str):
                                add_image(img)
                            elif isinstance(img, list):
                                for i in img:
                                    if i:
                                        add_image(i)
                                        if len(images) >= 5:
                                            break
                        if len(images) >= 5:
                            break
        
        # Метод 2: Ищем изображения в других галереях (только если не нашли в media-gallery)
        # Если уже нашли в media-gallery, пропускаем этот метод
        if len(images) == 0:
            # Ищем другие галереи
            product_gallery = soup.find_all(['div', 'section', 'ul', 'figure', 'li'], 
                                           class_=re.compile(r'gallery|slider|carousel|product.*image|image.*gallery|media|photo|thumbnail|slide', re.I))
            
            # Также ищем по data-атрибутам галереи
            if not product_gallery:
                product_gallery = soup.find_all(attrs={'data-product-images': True})
            
            # Ищем по ID и классам, которые могут содержать галерею
            if not product_gallery:
                product_gallery = soup.find_all(id=re.compile(r'product.*gallery|gallery|images|media', re.I))
            
            # Если нашли галерею, ищем изображения там
            if product_gallery:
                for gallery in product_gallery:
                    # Ищем ссылки на изображения (они часто в href)
                    for link in gallery.find_all('a', href=True):
                        href = link.get('href')
                        if href and ('cdn/shop/files' in href or 'cdn/shop/products' in href):
                            clean_url = href.split('?')[0]
                            if clean_url.startswith('//'):
                                clean_url = 'https:' + clean_url
                            elif clean_url.startswith('/'):
                                clean_url = 'https://bouchrafilalilahlou.com' + clean_url
                            add_image(clean_url)
                            if len(images) >= 5:
                                break
                    
                    for img in gallery.find_all('img'):
                        # Пропускаем маленькие иконки
                        img_class = img.get('class', [])
                        img_class_str = ' '.join(img_class) if isinstance(img_class, list) else str(img_class)
                        if any(skip in img_class_str.lower() for skip in ['icon', 'logo', 'thumb', 'badge', 'avatar']):
                            continue
                        
                        # Пропускаем маленькие изображения
                        width = img.get('width', '')
                        height = img.get('height', '')
                        if width and height:
                            try:
                                w, h = int(str(width)), int(str(height))
                                if w < 150 or h < 150:  # Пропускаем маленькие
                                    continue
                            except:
                                pass
                        
                        for attr in ['src', 'data-manual-src', 'data-src', 'data-lazy-src', 'data-original', 'data-image', 'data-product-image']:
                            src = img.get(attr)
                            if src:
                                # Если это локальный путь, ищем оригинальный URL
                                if src.startswith('./') and '_files' in src:
                                    filename = src.split('/')[-1]
                                    parent_link = img.find_parent('a', href=True)
                                    if parent_link:
                                        original_url = parent_link.get('href')
                                        if original_url and ('cdn/shop/files' in original_url or 'cdn/shop/products' in original_url):
                                            clean_url = original_url.split('?')[0]
                                            if clean_url.startswith('//'):
                                                clean_url = 'https:' + clean_url
                                            add_image(clean_url)
                                            break
                                elif 'cdn/shop/files' in src or 'cdn/shop/products' in src:
                                    add_image(src)
                                    if len(images) >= 5:
                                        break
                        
                        if len(images) >= 5:
                            break
                        if len(images) >= 5:
                            break
        
        # Если media-gallery не нашли, ищем другие галереи (только если не нашли в media-gallery)
        if len(images) == 0:
            product_gallery = soup.find_all(['div', 'section', 'ul', 'figure', 'li'], 
                                           class_=re.compile(r'gallery|slider|carousel|product.*image|image.*gallery|media|photo|thumbnail|slide', re.I))
            
            # Также ищем по data-атрибутам галереи
            if not product_gallery:
                product_gallery = soup.find_all(attrs={'data-product-images': True})
            
            # Ищем по ID и классам, которые могут содержать галерею
            if not product_gallery:
                product_gallery = soup.find_all(id=re.compile(r'product.*gallery|gallery|images|media', re.I))
            
            # Если нашли галерею, ищем изображения там
            if product_gallery:
                for gallery in product_gallery:
                    # Ищем ссылки на изображения (они часто в href)
                    for link in gallery.find_all('a', href=True):
                        href = link.get('href')
                        if href and 'cdn/shop/files' in href:
                            clean_url = href.split('?')[0]
                            if clean_url.startswith('//'):
                                clean_url = 'https:' + clean_url
                            elif clean_url.startswith('/'):
                                clean_url = 'https://bouchrafilalilahlou.com' + clean_url
                            add_image(clean_url)
                            if len(images) >= 5:
                                break
                    
                    for img in gallery.find_all('img'):
                        # Пропускаем маленькие иконки
                        img_class = img.get('class', [])
                        img_class_str = ' '.join(img_class) if isinstance(img_class, list) else str(img_class)
                        if any(skip in img_class_str.lower() for skip in ['icon', 'logo', 'thumb', 'badge', 'avatar']):
                            continue
                        
                        # Пропускаем маленькие изображения
                        width = img.get('width', '')
                        height = img.get('height', '')
                        if width and height:
                            try:
                                w, h = int(str(width)), int(str(height))
                                if w < 150 or h < 150:  # Пропускаем маленькие
                                    continue
                            except:
                                pass
                        
                        for attr in ['src', 'data-manual-src', 'data-src', 'data-lazy-src', 'data-original', 'data-image', 'data-product-image']:
                            src = img.get(attr)
                            if src:
                                # Если это локальный путь, ищем оригинальный URL
                                if src.startswith('./') and '_files' in src:
                                    filename = src.split('/')[-1]
                                    parent_link = img.find_parent('a', href=True)
                                    if parent_link:
                                        original_url = parent_link.get('href')
                                        if original_url and 'cdn/shop/files' in original_url:
                                            clean_url = original_url.split('?')[0]
                                            if clean_url.startswith('//'):
                                                clean_url = 'https:' + clean_url
                                            add_image(clean_url)
                                            break
                                elif 'cdn/shop/files' in src:
                                    add_image(src)
                                    if len(images) >= 5:
                                        break
                        
                        if len(images) >= 5:
                            break
                    if len(images) >= 5:
                        break
        
        # Метод 2.5: Ищем все изображения с именами файлов, похожими на изображения продукта
        # Если уже нашли хотя бы одно изображение, ищем другие с похожими именами
        if len(images) > 0 and len(images) < 5:
            # Берем базовое имя первого изображения
            first_img = images[0]
            if 'files/' in first_img:
                base_name = first_img.split('files/')[-1].split('.')[0]
                # Ищем другие изображения с похожими именами
                all_imgs = soup.find_all('img')
                for img in all_imgs:
                    for attr in ['src', 'data-manual-src', 'data-src', 'data-lazy-src']:
                        src = img.get(attr)
                        if src and 'cdn/shop/files' in src:
                            # Проверяем, что это не то же самое изображение
                            if src not in images and normalize_url_for_comparison(src) not in seen_bases:
                                # Проверяем, что это изображение продукта (не иконка)
                                if not any(skip in src.lower() for skip in ['icon', 'logo', 'thumb', 'badge']):
                                    add_image(src)
                                    if len(images) >= 5:
                                        break
                    if len(images) >= 5:
                        break
        
        # Если галереи не нашли, ищем все img теги на странице
        # Более широкий поиск - все изображения с cdn/shop
        if len(images) < 5:
            all_images = soup.find_all('img')
            for img in all_images:
                # Пропускаем только явные иконки и логотипы
                img_class = img.get('class', [])
                img_class_str = ' '.join(img_class) if isinstance(img_class, list) else str(img_class)
                if any(skip in img_class_str.lower() for skip in ['icon', 'logo', 'avatar', 'badge', 'favicon']):
                    continue
                
                # Пропускаем очень маленькие изображения (вероятно иконки)
                width = img.get('width', '')
                height = img.get('height', '')
                if width and height:
                    try:
                        w, h = int(str(width)), int(str(height))
                        if w < 80 or h < 80:  # Пропускаем очень маленькие изображения
                            continue
                    except:
                        pass
                
                # Проверяем различные атрибуты
                for attr in ['src', 'data-manual-src', 'data-src', 'data-lazy-src', 'data-original', 'data-image']:
                    src = img.get(attr)
                    if src and 'cdn/shop' in src:
                        # Пропускаем только явные иконки
                        if any(skip in src.lower() for skip in ['icon', 'logo', 'avatar', 'badge', 'favicon']):
                            continue
                        add_image(src)
                        if len(images) >= 5:
                            break
                
                # Также проверяем srcset - берем URL из srcset
                if len(images) < 5:
                    srcset = img.get('srcset') or img.get('data-manual-srcset')
                    if srcset:
                        # Парсим srcset и берем URL с наибольшим размером (обычно это оригинал)
                        items = srcset.split(',')
                        # Сортируем по размеру (если указан) и берем самый большой
                        urls_with_sizes = []
                        for item in items:
                            parts = item.strip().split()
                            if parts:
                                url = parts[0]
                                size = 0
                                if len(parts) > 1:
                                    try:
                                        size = int(parts[1].replace('w', '').replace('x', ''))
                                    except:
                                        pass
                                urls_with_sizes.append((url, size))
                        
                        # Берем URL с наибольшим размером
                        if urls_with_sizes:
                            urls_with_sizes.sort(key=lambda x: x[1], reverse=True)
                            first_url = urls_with_sizes[0][0]
                            if first_url and 'cdn/shop' in first_url:
                                if not any(skip in first_url.lower() for skip in ['icon', 'logo', 'avatar', 'badge']):
                                    add_image(first_url)
                                    if len(images) >= 5:
                                        break
                
                if len(images) >= 5:
                    break
        
        # Метод 3: Из og:image (если еще не набрали достаточно) - ПРОПУСКАЕМ, чтобы не добавлять лишние
        # og:image часто дублирует первое изображение из галереи
        # if len(images) < 3:
        #     og_image = soup.find('meta', property='og:image')
        #     if og_image:
        #         img_url = og_image.get('content', '')
        #         if img_url:
        #             add_image(img_url)
        
        # Метод 4: Ищем в sticky-atc (sticky add to cart) - ПРОПУСКАЕМ, чтобы не добавлять лишние
        # if len(images) < 3:
        #     sticky_atc = soup.find('sticky-atc')
        #     if sticky_atc:
        #         sticky_img = sticky_atc.find('img')
        #         if sticky_img:
        #             for attr in ['src', 'data-manual-src']:
        #                 src = sticky_img.get(attr)
        #                 if src:
        #                     add_image(src)
        #                     break
        
        # Метод 5: Ищем изображения в JavaScript коде - ПРОПУСКАЕМ, чтобы не добавлять лишние
        # (закомментировано, чтобы не добавлять мусор)
        
        # Метод 6: Ищем все img теги БЕЗ фильтров (последняя попытка, только если ничего не нашли)
        if len(images) == 0:
            all_imgs_final = soup.find_all('img')
            for img in all_imgs_final:
                for attr in ['src', 'data-manual-src', 'data-src', 'data-lazy-src', 'data-original', 'data-image']:
                    src = img.get(attr)
                    if src and 'cdn/shop' in src:
                        # Пропускаем только явные иконки
                        if any(skip in src.lower() for skip in ['icon', 'logo', 'badge', 'avatar']):
                            continue
                        # Пропускаем очень маленькие файлы
                        if any(skip in src.lower() for skip in ['16x16', '32x32', '48x48', '64x64']):
                            continue
                        add_image(src)
                        if len(images) >= 5:
                            break
                if len(images) >= 5:
                    break
        
        # Убираем дубликаты (на всякий случай)
        unique_images = []
        seen = set()
        for img in images:
            if img and img not in seen:
                seen.add(img)
                unique_images.append(img)
        
        # НЕ дублируем изображения! Возвращаем только те, что нашли
        # Если меньше 3, это нормально - значит на странице меньше изображений
        return unique_images[:5]  # Возвращаем максимум 5 разных изображений
    
    def determine_page_type(self, soup):
        """Определяет тип страницы (1 или 2)"""
        json_ld = self.extract_json_ld(soup)
        
        if json_ld.get('@type') == 'ProductGroup':
            return 2  # Страница с вариантами размеров
        elif json_ld.get('@type') == 'Product':
            return 1  # Страница с одним продуктом
        
        # Альтернативный метод: проверяем наличие вариантов в ShopifyAnalytics
        analytics = self.extract_shopify_analytics(soup)
        variants = analytics.get('variants', [])
        if len(variants) > 1:
            return 2
        
        return 1
    
    def has_video_in_gallery(self, soup):
        """Проверяет, есть ли видео в галерее продукта"""
        media_gallery = soup.find('media-gallery')
        if not media_gallery:
            return False
        
        # Метод 1: Ищем deferred-media с классом product-media--video (самый надежный способ)
        video_media = media_gallery.find_all('deferred-media', class_=re.compile(r'product-media--video', re.I))
        if video_media:
            return True
        
        # Метод 2: Ищем элементы с классом product-media--video
        video_classes = media_gallery.find_all(class_=re.compile(r'product-media--video', re.I))
        if video_classes:
            return True
        
        # Метод 3: Ищем элементы с data-video-type
        video_data = media_gallery.find_all(attrs={'data-video-type': True})
        if video_data:
            return True
        
        # Метод 4: Ищем video теги в галерее
        videos = media_gallery.find_all('video')
        if videos:
            return True
        
        # Метод 5: Ищем ссылки на видео (mp4, webm, youtube) в slider__item
        slider_items = media_gallery.find_all('div', class_=re.compile(r'slider__item', re.I))
        for item in slider_items:
            # Проверяем наличие deferred-media или product-media--video внутри слайда
            if item.find('deferred-media', class_=re.compile(r'product-media--video', re.I)):
                return True
            if item.find(class_=re.compile(r'product-media--video', re.I)):
                return True
            
            # Проверяем ссылки на видео
            links = item.find_all('a', href=True)
            for link in links:
                href = link.get('href', '').lower()
                if any(ext in href for ext in ['.mp4', '.webm', 'youtube.com', 'youtu.be', 'vimeo.com']):
                    return True
        
        # Метод 6: Ищем data-type="video" в slider__item
        for item in slider_items:
            video_data_type = item.find_all(attrs={'data-type': re.compile(r'video', re.I)})
            if video_data_type:
                return True
        
        return False
    
    def extract_sizes(self, soup):
        """Извлекает доступные размеры"""
        sizes = []
        
        # Метод 1: Из ShopifyAnalytics
        analytics = self.extract_shopify_analytics(soup)
        variants = analytics.get('variants', [])
        for variant in variants:
            public_title = variant.get('public_title', '')
            if public_title:
                sizes.append(public_title)
        
        # Метод 2: Из JSON-LD ProductGroup
        json_ld = self.extract_json_ld(soup)
        if json_ld.get('@type') == 'ProductGroup':
            variants = json_ld.get('hasVariant', [])
            for variant in variants:
                name = variant.get('name', '')
                # Извлекаем размер из названия (например, "Product - S")
                if ' - ' in name:
                    size = name.split(' - ')[-1]
                    if size not in sizes:
                        sizes.append(size)
        
        # Метод 3: Из HTML - ищем кнопки размеров
        if not sizes:
            size_buttons = soup.find_all(['input', 'button', 'label'], 
                                        class_=re.compile(r'size|variant|option', re.I))
            for btn in size_buttons:
                value = btn.get('value') or btn.get_text(strip=True)
                if value and len(value) <= 5 and value.upper() in ['S', 'M', 'L', 'XL', 'XS', 'XXL']:
                    if value.upper() not in sizes:
                        sizes.append(value.upper())
        
        return sorted(set(sizes))
    
    def extract_color(self, soup, title, description):
        """Извлекает цвет из названия или описания"""
        colors = ['black', 'white', 'red', 'blue', 'green', 'yellow', 'pink', 
                 'purple', 'brown', 'grey', 'gray', 'beige', 'navy', 'crimson',
                 'azure', 'amber', 'rose', 'midnight', 'sky', 'pearl', 'velvet']
        
        text = (title + ' ' + description).lower()
        
        for color in colors:
            if color in text:
                return color.capitalize()
        
        return ''
    
    def extract_category(self, soup):
        """Извлекает категорию"""
        # Из JSON-LD
        json_ld = self.extract_json_ld(soup)
        if json_ld and 'category' in json_ld:
            return json_ld['category']
        
        # Из ShopifyAnalytics
        analytics = self.extract_shopify_analytics(soup)
        if 'type' in analytics:
            return analytics['type']
        
        # Из breadcrumbs
        breadcrumbs = soup.find('nav', class_='breadcrumbs')
        if breadcrumbs:
            links = breadcrumbs.find_all('a')
            if len(links) > 1:
                return links[-2].get_text(strip=True)
        
        return ''
    
    def parse_html_file(self, filepath):
        """Парсит HTML файл и извлекает данные"""
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                html = f.read()
            
            soup = BeautifulSoup(html, 'html.parser')
            
            # Извлекаем данные
            json_ld = self.extract_json_ld(soup)
            meta = self.extract_meta_tags(soup)
            analytics = self.extract_shopify_analytics(soup)
            
            page_type = self.determine_page_type(soup)
            images = self.extract_images(soup, page_type)
            sizes = self.extract_sizes(soup)
            
            # Определяем, есть ли видео в галерее продукта
            has_video = self.has_video_in_gallery(soup)
            
            # Отладочная информация об изображениях
            print(f"  [Отладка] Найдено изображений: {len(images)}, Тип страницы: {page_type}, Видео: {'да' if has_video else 'нет'}")
            if images:
                for i, img in enumerate(images[:5], 1):
                    # Показываем имя файла для удобства
                    filename = img.split('/')[-1] if '/' in img else img
                    print(f"    {i}. {filename}")
            else:
                print(f"    ⚠ Изображения не найдены!")
                # Показываем, что было найдено в HTML
                total_imgs = len(soup.find_all('img'))
                print(f"    Всего img тегов на странице: {total_imgs}")
            
            # Определяем название
            name = meta.get('title', '')
            if not name and json_ld:
                name = json_ld.get('name', '')
            if not name:
                h1 = soup.find('h1')
                if h1:
                    name = h1.get_text(strip=True)
            
            # Описание
            description = meta.get('description', '')
            if not description and json_ld:
                description = json_ld.get('description', '')
            
            # URL
            url = meta.get('canonical', '')
            if not url:
                # Пытаемся извлечь из сохраненного URL в комментарии
                match = re.search(r'saved from url=\([^)]+\)([^\s]+)', html)
                if match:
                    url = match.group(1)
            
            # ID продукта
            product_id = analytics.get('id', '')
            if not product_id and json_ld:
                if json_ld.get('@type') == 'ProductGroup':
                    product_id = json_ld.get('productGroupID', '')
            
            # Бренд
            brand = 'Bouchra Filali Lahlou'
            if json_ld and 'brand' in json_ld:
                brand_name = json_ld['brand']
                if isinstance(brand_name, dict):
                    brand = brand_name.get('name', brand)
                elif isinstance(brand_name, str):
                    brand = brand_name
            
            # Article (SKU или ID)
            article = product_id
            
            # Gender
            gender = 'female'  # По умолчанию для женской одежды
            
            # Color
            color = self.extract_color(soup, name, description)
            
            # Category
            category = self.extract_category(soup)
            
            # Обработка изображений по новой логике в зависимости от типа страницы
            image2 = ''
            ext_images = []
            
            num_images = len(images)
            
            if page_type == 1:
                # Тип 1: Страница с одним продуктом
                if num_images == 2:
                    # Если 2 фото: Image2 = 2-е фото, Ext Images = 1-е фото
                    image2 = images[1]
                    ext_images.append(images[0])
                elif num_images == 3 or num_images == 4:
                    if has_video:
                        # Если 3-4 фото + видео: Image2 = 2-е фото, Ext Images = 1-е и 3-е
                        image2 = images[1]
                        ext_images.append(images[0])
                        if num_images >= 3:
                            ext_images.append(images[2])
                    else:
                        # Если 3-4 фото без видео: Image2 = 3-е фото, Ext Images = 1-е и 2-е
                        if num_images >= 3:
                            image2 = images[2]
                            ext_images.append(images[0])
                            ext_images.append(images[1])
                        else:
                            # Если только 2 фото
                            image2 = images[1]
                            ext_images.append(images[0])
                elif num_images > 4:
                    # Если более 4 фото (с видео или без): Image2 = 3-е фото, Ext Images = 1-е и 2-е
                    image2 = images[2]
                    ext_images.append(images[0])
                    ext_images.append(images[1])
                elif num_images == 1:
                    # Если только 1 фото: Image2 = 1-е фото
                    image2 = images[0]
            else:
                # Тип 2: Страница с вариантами размеров (ProductGroup)
                if num_images == 2:
                    # Если 2 фото: Image2 = 2-е фото, Ext Images = 1-е фото
                    image2 = images[1]
                    ext_images.append(images[0])
                elif num_images > 2:
                    # Если более 2 фото: Image2 = 1-е фото, Ext Images = 2-е и 3-е
                    image2 = images[0]
                    ext_images.append(images[1])
                    if num_images >= 3:
                        ext_images.append(images[2])
                elif num_images == 1:
                    # Если только 1 фото: Image2 = 1-е фото
                    image2 = images[0]
            
            # ID2 и Combine (пока пустые)
            id2 = ''
            combine = ''
            
            # Функция для очистки кавычек из строк
            def clean_quotes(text):
                """Удаляет только проблемные кавычки: "", '' и " (но не одинарные ' сами по себе)"""
                if not text:
                    return text
                text = str(text)
                # Удаляем только двойные кавычки и их комбинации (но не одинарные кавычки)
                text = text.replace('""', '').replace("''", '').replace('"', '')
                return text.strip()
            
            return {
                'URL': clean_quotes(url),
                'ID': clean_quotes(str(product_id)),
                'Name': clean_quotes(name),
                'Brand': clean_quotes(brand),
                'Article': clean_quotes(str(article)),
                'Gender': clean_quotes(gender),
                'Image2': clean_quotes(image2),
                'Ext Images': clean_quotes(','.join(ext_images)),
                'Description': clean_quotes(description.replace('\n', ' ').strip()),
                'Sizes': clean_quotes(','.join(sizes)),
                'Color': clean_quotes(color),
                'Category': clean_quotes(category),
                'ID2': clean_quotes(id2),
                'Combine': clean_quotes(combine)
            }
            
        except Exception as e:
            print(f"Ошибка при парсинге {filepath}: {e}")
            import traceback
            traceback.print_exc()
            return None


def load_urls_from_file(filename='links.txt'):
    """Загружает URL из файла или возвращает пустой список"""
    urls = []
    if os.path.exists(filename):
        with open(filename, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):
                    urls.append(line)
    return urls

def get_urls_from_terminal():
    """Запрашивает URL у пользователя через терминал"""
    urls = []
    print("\n" + "=" * 60)
    print("ВВОД ССЫЛОК (введите пустую строку для завершения)")
    print("=" * 60)
    print("Введите ссылки на товары (по одной на строку):")
    print("(Нажмите Enter на пустой строке, чтобы завершить ввод)\n")
    
    while True:
        url = input("Ссылка: ").strip()
        if not url:
            break
        if url.startswith('http'):
            urls.append(url)
            print(f"  ✓ Добавлено: {url}")
        else:
            print(f"  ⚠ Пропущено (не является валидной ссылкой): {url}")
    
    return urls

def cleanup_downloaded_pages(output_dir='downloaded_pages'):
    """Очищает папку с загруженными страницами"""
    output_path = Path(output_dir)
    if output_path.exists():
        print(f"Очистка папки {output_dir}...")
        try:
            # Удаляем все файлы и папки
            for item in output_path.iterdir():
                if item.is_dir():
                    shutil.rmtree(item)
                else:
                    item.unlink()
            print(f"✓ Папка {output_dir} очищена")
        except Exception as e:
            print(f"⚠ Ошибка при очистке {output_dir}: {e}")
    else:
        output_path.mkdir(exist_ok=True)

def main():
    # Очищаем старые файлы при запуске
    cleanup_downloaded_pages()
    
    # Загружаем URL из файла или запрашиваем в терминале
    urls = load_urls_from_file('links.txt')
    
    if not urls:
        print("\nФайл links.txt пустой или не найден.")
        urls = get_urls_from_terminal()
        
        if not urls:
            print("\n⚠ Не указано ни одной ссылки. Выход.")
            return
    
    print(f"\n✓ Загружено {len(urls)} ссылок для обработки")
    
    parser = BouchraParser()
    
    # Шаг 1: Скачиваем все страницы
    print("=" * 60)
    print("ШАГ 1: Скачивание HTML страниц")
    print("=" * 60)
    
    downloaded_files = []
    for url in urls:
        filepath = parser.download_page(url)
        if filepath:
            downloaded_files.append(filepath)
    
    # Шаг 2: Парсим скачанные файлы
    print("\n" + "=" * 60)
    print("ШАГ 2: Парсинг данных из HTML файлов")
    print("=" * 60)
    
    results = []
    for filepath in downloaded_files:
        print(f"\nПарсинг: {filepath.name}")
        data = parser.parse_html_file(filepath)
        if data:
            results.append(data)
            print(f"  ✓ Название: {data.get('Name', 'N/A')}")
            print(f"  ✓ ID: {data.get('ID', 'N/A')}")
            print(f"  ✓ Изображений: {len([x for x in [data.get('Image2')] + data.get('Ext Images', '').split(',') if x])}")
    
    # Шаг 3: Сохраняем в CSV
    print("\n" + "=" * 60)
    print("ШАГ 3: Сохранение в CSV")
    print("=" * 60)
    
    csv_filename = "bouchra_products.csv"
    fieldnames = ['URL', 'ID', 'Name', 'Brand', 'Article', 'Gender', 'Image2', 
                  'Ext Images', 'Description', 'Sizes', 'Color', 'Category', 'ID2', 'Combine']
    
    with open(csv_filename, 'w', newline='', encoding='utf-8-sig') as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames, delimiter=';')
        writer.writeheader()
        for result in results:
            writer.writerow(result)
    
    print(f"\n✓ Сохранено {len(results)} товаров в {csv_filename}")
    print("\nГотово!")


if __name__ == '__main__':
    main()

