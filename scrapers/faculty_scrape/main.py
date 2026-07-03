import httpx
from selectolax.parser import HTMLParser
from urllib.parse import urljoin
import re

start_url = "https://www.sc.sdu.edu.cn/szdw/sbds.htm"
base_url = "https://faculty.sdu.edu.cn/"
HEADERS ={
    "User-Agent": "Mozilla/5.0"
}

def fetch(url):
    """获取页面HTML"""
    with httpx.Client(headers=HEADERS, timeout=10, follow_redirects=True) as client:
        r = client.get(url)
        r.raise_for_status()
        return r.text

def parse_list(html: str):
    """解析列表页-> 提取详情页链接"""
    tree = HTMLParser(html)
    links = []
    content = tree.css_first("div#vsb_content")
    if content is None:
        return links
    a_tags = content.css('a')
    for a in a_tags:
        href = a.attributes.get('href')
        if not href:
            continue
        full_url = urljoin(base_url, href)
        if not full_url.endswith((".html", ".htm", "/")):
            full_url += "/"
        links.append(full_url)

    return list(set(links))

def parse_detail(detail_html: str, url: str):
    """解析详情页"""
    tree = HTMLParser(detail_html)
    INFO_CLASS_RE = re.compile(
        r"(jb[_-]?xx|gr[_-]?xx|gr[_-]?jj|js[_-]?jj|ds[_-]?jj|xx[_-]?jj|"
        r"profile|intro|resume|info|teacher|person|base)",
        re.I
    )
    NAME_FROM_INTRO_RE = re.compile(
        r"([\u4e00-\u9fa5]{2,4})\s*[，,]\s*"
        r"(博士|硕士|教授|副教授|讲师|研究员|副研究员|博导|硕导|博士生导师|硕士生导师)"
    )

    def get_info_block(tree):
        """
        找到最像“个人简介正文”的信息块
        """
        candidates = []
        for node in tree.css("[class], [id]"):
            cls = node.attributes.get("class", "")
            id_ = node.attributes.get("id", "")
            mark = f"{cls} {id_}"
            if INFO_CLASS_RE.search(mark):
                text = node.text(separator="\n", strip=True)
                if len(text) < 10:
                    continue
                candidates.append((len(text), node))
        if not candidates:
            return None

        # 个人简介正文通常文本最长，所以优先返回最长的信息块
        candidates.sort(reverse=True, key=lambda x: x[0])
        return candidates[0][1]

    def safe_text(selector):
        node = tree.css_first(selector)
        return node.text(strip=True) if node else ""

    def get_name(tree):
        """
        从个人简介正文开头提取姓名
        """
        block = get_info_block(tree)
        if block is None:
            return ""
        text = block.text(separator="\n", strip=True)
        NAME_RE = re.compile(
            r"(?:个人简介|个人简历|教师简介|导师简介|Personal Profile|Profile)?\s*"
            r"([\u4e00-\u9fa5]{2,4})\s*[，,]\s*"
            r"(博士|硕士|教授|副教授|讲师|研究员|副研究员|博导|硕导|博士生导师|硕士生导师)"
        )
        text = re.sub(r"\s+", "", text)
        m = NAME_RE.search(text)
        return m.group(1) if m else ""

    def get_title() -> str:
        pass

    def get_email():
        emails = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", detail_html)
        if emails:
            data["email"] = emails[0]

    data = {
        "name": get_name(tree),
        "title": get_title(),
        "email": "",
        "profile_url": url
    }
    return data

def main():
    print("Fetching list page...")
    html = fetch(start_url)
    print("Parsing list page")
    links = parse_list(html)
    print(f"Found {len(links)} profiles")

    results = []
    for i, url in enumerate(links):
        print(f"[{i + 1}/{len(links)}] {url}")
        try:
            detail_html = fetch(url)
            data = parse_detail(detail_html, url)
            results.append(data)
        except httpx.HTTPStatusError as e:
            # 404、301、403 这类状态码错误
            print(f"⚠️ 状态码异常 {e.response.status_code}，跳过 {url}")
            continue
        except httpx.TransportError as e:
            # 超时、连接失败、网络不通
            print(f"⚠️ 网络请求失败，跳过 {url}，错误：{str(e)}")
            continue
        except Exception as e:
            # 兜底捕获其余未知错误，防止程序整体崩溃
            print(f"⚠️ 未知异常，跳过 {url}，错误：{str(e)}")
            continue

    import json
    with open("teacher.json", "w", encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print("Done -> teachers.json")

if __name__ == "__main__":
    main()