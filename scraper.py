import re
import time
import json
import traceback
from typing import Dict, List, Optional, Tuple
import requests
from bs4 import BeautifulSoup

CARLIST_URL = "https://www.iauc.co.jp/market/carlist"
DETAIL_URL_TMPL = "https://www.iauc.co.jp/detail/?vehicleId={vid}&owner_id=&from=marketvehicle&id="

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}

class IAucScraper:
    def __init__(self, cookie_string: str):
        self.session = self._get_session(cookie_string)

    def _parse_cookie_string(self, cookie_str: str) -> Dict[str, str]:
        s = re.sub(r"[\r\n]+", " ", cookie_str).strip()
        cookies = {}
        for part in [p.strip() for p in s.split(";") if p.strip()]:
            if "=" in part:
                k, v = part.split("=", 1)
                cookies[k.strip()] = v.strip()
        return cookies

    def _get_session(self, cookie_str: str) -> requests.Session:
        sess = requests.Session()
        sess.headers.update(HEADERS)
        jar = requests.cookies.RequestsCookieJar()
        for k, v in self._parse_cookie_string(cookie_str).items():
            jar.set(k, v)
        sess.cookies.update(jar)
        return sess

    def get_vehicle_ids(self, url: str = CARLIST_URL) -> List[str]:
        """carlistから全vehicleIdを取得"""
        try:
            r = self.session.get(url, timeout=30)
            r.encoding = r.apparent_encoding or r.encoding
            if r.status_code != 200:
                raise RuntimeError(f"carlist HTTP {r.status_code}")

            soup = BeautifulSoup(r.text, "html.parser")
            vids = []
            for tr in soup.select("table#carlist tr[data-vid]"):
                vid = tr.get("data-vid", "").strip()
                if vid:
                    vids.append(vid)

            return list(dict.fromkeys(vids))  # 重複排除・順序維持
        except Exception as e:
            raise RuntimeError(f"車両ID取得エラー: {str(e)}")

    def _build_detail_url(self, vid: str, tid: Optional[str] = None) -> str:
        base = DETAIL_URL_TMPL.format(vid=vid)
        if tid:
            return base + f"&__tid={tid}"
        return base

    def _norm_text(self, html_node) -> str:
        """HTML要素からテキストを正規化して取得"""
        if html_node is None:
            return ""

        for br in html_node.find_all("br"):
            br.replace_with(" / ")
        txt = html_node.get_text(" ", strip=True)
        txt = txt.replace("\xa0", " ").strip()
        txt = re.sub(r"\s{2,}", " ", txt)
        return txt

    def _extract_maker_model(self, html: str) -> Tuple[str, str]:
        """詳細ページからメーカーと車名を抽出"""
        soup = BeautifulSoup(html, "html.parser")

        detail = soup.select_one("#detail")
        if detail is None:
            return "", ""

        rows = detail.find_all("div", class_="row", recursive=False)
        maker, carname = "", ""
        target_nodes = []

        if rows:
            target_nodes = rows[0].select("#detail-name")

        if not target_nodes:
            target_nodes = soup.select("#detail-name")

        if target_nodes:
            node = target_nodes[0]
            ps = node.find_all("p")
            if len(ps) >= 1:
                maker = self._norm_text(ps[0]).replace("\u00a0", "").strip()
            if len(ps) >= 2:
                carname = self._norm_text(ps[1]).replace("\u00a0", "").strip()

        return maker, carname

    def _parse_detail_divs(self, html: str) -> Tuple[Dict[str, str], Dict[str, str]]:
        """詳細ページの属性と会場情報を解析"""
        soup = BeautifulSoup(html, "html.parser")

        def collect_pairs(container_selector: str) -> Dict[str, str]:
            out = {}
            cont = soup.select_one(container_selector)
            if not cont:
                return out

            for blk in cont.select(".like-tbl"):
                h4 = blk.find("h4")
                p = blk.find("p")
                key = h4.get_text(" ", strip=True) if h4 else ""
                val = self._norm_text(p)

                if not key:
                    continue

                base = key
                idx = 2
                while key in out:
                    key = f"{base}#{idx}"
                    idx += 1
                out[key] = val
            return out

        attr_pairs = collect_pairs("#detail-attr")
        venue_pairs = collect_pairs("#detail-venue")
        return attr_pairs, venue_pairs

    def get_vehicle_detail(self, vid: str, tid: Optional[str] = None, delay: float = 0.4) -> Dict:
        """車両詳細情報を取得"""
        url = self._build_detail_url(vid, tid)

        try:
            r = self.session.get(url, timeout=30)
            r.encoding = r.apparent_encoding or r.encoding

            if r.status_code != 200:
                return {"vehicleId": vid, "status": r.status_code, "url": url, "error": f"HTTP {r.status_code}"}

            try:
                maker, carname = self._extract_maker_model(r.text)
            except Exception as e:
                maker, carname = "", ""

            try:
                attr, venue = self._parse_detail_divs(r.text)
            except Exception as e:
                attr, venue = {}, {}

            rec = {
                "vehicleId": vid,
                "status": 200,
                "url": url,
                "detail::メーカー": maker,
                "detail::車名": carname,
                **{f"attr::{k}": v for k, v in attr.items()},
                **{f"venue::{k}": v for k, v in venue.items()},
            }

            time.sleep(delay)
            return rec

        except Exception as e:
            return {"vehicleId": vid, "status": 0, "url": url, "error": str(e)}

    def scrape_all_vehicles(self, max_vehicles: Optional[int] = None) -> List[Dict]:
        """全車両の詳細情報を取得"""
        try:
            vids = self.get_vehicle_ids()
            if max_vehicles:
                vids = vids[:max_vehicles]

            results = []
            for i, vid in enumerate(vids, 1):
                detail = self.get_vehicle_detail(vid)
                results.append(detail)

                if i % 10 == 0:
                    print(f"進捗: {i}/{len(vids)}")

            return results
        except Exception as e:
            raise RuntimeError(f"スクレイピングエラー: {str(e)}")

class DataProcessor:
    """スクレイピング結果の加工処理"""

    @staticmethod
    def to_full_kana(s: str) -> str:
        """半角カナから全角カナへの変換"""
        if not s:
            return ""

        # 半角カナから全角カナへの変換マップ
        hankaku_kana_map = {
            'ｶﾞ': 'ガ', 'ｷﾞ': 'ギ', 'ｸﾞ': 'グ', 'ｹﾞ': 'ゲ', 'ｺﾞ': 'ゴ',
            'ｻﾞ': 'ザ', 'ｼﾞ': 'ジ', 'ｽﾞ': 'ズ', 'ｾﾞ': 'ゼ', 'ｿﾞ': 'ゾ',
            'ﾀﾞ': 'ダ', 'ﾁﾞ': 'ヂ', 'ﾂﾞ': 'ヅ', 'ﾃﾞ': 'デ', 'ﾄﾞ': 'ド',
            'ﾊﾞ': 'バ', 'ﾋﾞ': 'ビ', 'ﾌﾞ': 'ブ', 'ﾍﾞ': 'ベ', 'ﾎﾞ': 'ボ',
            'ﾊﾟ': 'パ', 'ﾋﾟ': 'ピ', 'ﾌﾟ': 'プ', 'ﾍﾟ': 'ペ', 'ﾎﾟ': 'ポ',
            'ｱ': 'ア', 'ｲ': 'イ', 'ｳ': 'ウ', 'ｴ': 'エ', 'ｵ': 'オ',
            'ｶ': 'カ', 'ｷ': 'キ', 'ｸ': 'ク', 'ｹ': 'ケ', 'ｺ': 'コ',
            'ｻ': 'サ', 'ｼ': 'シ', 'ｽ': 'ス', 'ｾ': 'セ', 'ｿ': 'ソ',
            'ﾀ': 'タ', 'ﾁ': 'チ', 'ﾂ': 'ツ', 'ﾃ': 'テ', 'ﾄ': 'ト',
            'ﾅ': 'ナ', 'ﾆ': 'ニ', 'ﾇ': 'ヌ', 'ﾈ': 'ネ', 'ﾉ': 'ノ',
            'ﾊ': 'ハ', 'ﾋ': 'ヒ', 'ﾌ': 'フ', 'ﾍ': 'ヘ', 'ﾎ': 'ホ',
            'ﾏ': 'マ', 'ﾐ': 'ミ', 'ﾑ': 'ム', 'ﾒ': 'メ', 'ﾓ': 'モ',
            'ﾔ': 'ヤ', 'ﾕ': 'ユ', 'ﾖ': 'ヨ',
            'ﾗ': 'ラ', 'ﾘ': 'リ', 'ﾙ': 'ル', 'ﾚ': 'レ', 'ﾛ': 'ロ',
            'ﾜ': 'ワ', 'ｦ': 'ヲ', 'ﾝ': 'ン',
            'ｧ': 'ァ', 'ｨ': 'ィ', 'ｩ': 'ゥ', 'ｪ': 'ェ', 'ｫ': 'ォ',
            'ｬ': 'ャ', 'ｭ': 'ュ', 'ｮ': 'ョ', 'ｯ': 'ッ',
            'ｰ': 'ー'
        }

        text = str(s).strip()

        # 濁点・半濁点の組み合わせを先に処理
        for hankaku, zenkaku in sorted(hankaku_kana_map.items(), key=lambda x: len(x[0]), reverse=True):
            text = text.replace(hankaku, zenkaku)

        return text

    @staticmethod
    def clean_maker(s: str) -> str:
        z = DataProcessor.to_full_kana(s)
        z = re.sub(r"【.*?】", "", z)
        z = re.sub(r"^\s*(株式会社|（株）|\(株\))", "", z)
        return z.strip()

    @staticmethod
    def parse_price_yen(*sources) -> int:
        """価格文字列から円に換算"""
        price_m_regex = re.compile(r'([0-9]+(?:\.[0-9]+)?)\s*万円')
        price_yen_regex = re.compile(r'([0-9][0-9,]*)\s*円')

        for s in sources:
            text = str(s) if s is not None else ""
            m = price_m_regex.search(text)
            if m:
                return int(round(float(m.group(1)) * 10000))
            m2 = price_yen_regex.search(text)
            if m2:
                return int(m2.group(1).replace(",", ""))
        return 0

    @staticmethod
    def extract_code(name_str: str, maker_str: str, hint: str = "") -> str:
        """型式抽出"""
        def _pick_from_text(s: str) -> str:
            if not s:
                return ""
            t = str(s).upper()

            # 排ガス記号-型式
            m = re.search(r'\b[0-9A-Z]{2,4}-([0-9A-Z]{4,8})\b', t)
            if m:
                return m.group(1)

            # 型式-シリアル
            m = re.search(r'\b([0-9A-Z]{4,8})-[0-9A-Z]{4,}\b', t)
            if m:
                return m.group(1)

            # 汎用4〜8連
            m = re.search(r'\b([0-9A-Z]{5,8})\b', t)
            if m:
                return m.group(1)
            m = re.search(r'\b([0-9A-Z]{4})\b', t)
            if m:
                return m.group(1)
            return ""

        for src in (hint, name_str):
            code = _pick_from_text(src)
            if code:
                return code
        return ""

    @staticmethod
    def split_name_code(name: str, maker: str, hint: str = "") -> tuple[str, str]:
        nz = DataProcessor.to_full_kana(name)
        car_name = nz.split()[0] if nz else ""
        code = DataProcessor.extract_code(nz, maker, hint)
        return car_name, code

    @staticmethod
    def process_scraped_data(raw_data: List[Dict]) -> List[Dict]:
        """スクレイピング結果を整形"""
        if not raw_data:
            return []

        # 列名のマッピング関数
        def find_col(sample_dict: Dict, candidates: List[str], substr_ok: bool = True) -> Optional[str]:
            cols = list(sample_dict.keys())
            low = {c: c.lower() for c in cols}

            # 完全一致を優先
            for cand in candidates:
                for c in cols:
                    if low[c] == cand.lower():
                        return c

            # 部分一致を試行
            if substr_ok:
                for cand in candidates:
                    for c in cols:
                        if cand.lower() in low[c]:
                            return c
            return None

        # サンプルレコードから列名を特定
        sample_record = raw_data[0] if raw_data else {}
        col_vid = find_col(sample_record, ["vehicleId", "vehicleid"])
        col_maker = find_col(sample_record, ["detail::メーカー", "メーカー"])
        col_name = find_col(sample_record, ["detail::車名", "車名", "モデル"])
        col_res = find_col(sample_record, ["venue::結果", "結果"])
        col_start = find_col(sample_record, ["venue::スタート", "スタート", "開始"])
        col_code_hint = find_col(sample_record, ["attr::型式", "型式"])

        records = []
        for row in raw_data:
            maker = DataProcessor.clean_maker(row.get(col_maker, "") if col_maker else "")
            car_name, code = DataProcessor.split_name_code(
                row.get(col_name, "") if col_name else "",
                maker,
                row.get(col_code_hint, "") if col_code_hint else ""
            )
            price = DataProcessor.parse_price_yen(
                row.get(col_res, "") if col_res else "",
                row.get(col_start, "") if col_start else ""
            )

            records.append({
                "vehicleId": row.get(col_vid, "") if col_vid else "",
                "金額": price,
                "メーカー": maker,
                "車名": car_name,
                "型式": code,
                "詳細URL": row.get("url", ""),
                "ステータス": row.get("status", ""),
                "エラー": row.get("error", "")
            })

        return records