import json
import re
import time
from dataclasses import dataclass, asdict
from urllib.parse import urljoin

import httpx
from selectolax.parser import HTMLParser


start_url = "https://www.sc.sdu.edu.cn/szdw/sbds.htm"
base_url = "https://faculty.sdu.edu.cn/"

HEADERS = {
    "User-Agent": "Mozilla/5.0"
}


@dataclass
class Mentor:
    name: str
    title: str
    email: str
    profile_url: str
    mentor_type: str = ""


def fetch(url: str) -> str:
    """获取页面 HTML"""
    with httpx.Client(headers=HEADERS, timeout=10, follow_redirects=True) as client:
        r = client.get(url)
        r.raise_for_status()

        if not r.encoding or r.encoding.lower() == "iso-8859-1":
            r.encoding = "utf-8"

        return r.text


def clean_text(text: str) -> str:
    """清洗文本：去掉多余空白"""
    return re.sub(r"\s+", "", text or "")


def is_chinese_name(text: str) -> bool:
    """
    判断一个字符串是否像中文姓名。

    正则逻辑：
    ^ 和 $：要求整个字符串完全匹配，不能只匹配其中一部分
    [\\u4e00-\\u9fff·]：允许中文字符，以及少数民族姓名中可能出现的中间点 ·
    {2,8}：姓名长度限制在 2 到 8 个字符
    """
    return bool(re.fullmatch(r"[\u4e00-\u9fff·]{2,8}", text or ""))


def normalize_profile_url(href: str) -> str:
    """把相对链接转成完整详情页链接"""
    full_url = urljoin(base_url, href)

    if not full_url.endswith((".html", ".htm", "/")):
        full_url += "/"

    return full_url


def choose_teacher_link(td):
    """
    从一个 td 单元格里挑出老师姓名和主页链接。
    """
    anchors = []

    for a in td.css("a[href]"):
        href = a.attributes.get("href", "")
        text = clean_text(a.text(strip=True))

        if not href or not text:
            continue

        anchors.append((text, normalize_profile_url(href)))

    if not anchors:
        return None

    # 最常见：<a href="...">蔡珣</a>
    for text, url in anchors:
        if is_chinese_name(text):
            return text, url

    # 兜底：名字被拆成多个 a，但 href 一样
    hrefs = {url for _, url in anchors}
    if len(hrefs) == 1:
        name = clean_text("".join(text for text, _ in anchors))
        if is_chinese_name(name):
            return name, anchors[0][1]

    return None


def parse_list(html: str):
    """
    解析列表页 -> 提取老师姓名、详情页链接、导师类型。
    """
    tree = HTMLParser(html)

    mentors = []
    seen_urls = set()
    mentor_type = ""

    content = tree.css_first("div#vsb_content")
    if content is None:
        return mentors

    for row in content.css("tr"):
        row_text = clean_text(row.text(separator="", strip=True))

        if "博士生导师" in row_text:
            mentor_type = "博士生导师"
            continue

        if "硕士生导师" in row_text:
            mentor_type = "硕士生导师"
            continue

        for td in row.css("td"):
            picked = choose_teacher_link(td)
            if picked is None:
                continue

            name, profile_url = picked

            if profile_url in seen_urls:
                continue

            seen_urls.add(profile_url)
            mentors.append(
                Mentor(
                    name=name,
                    title="",
                    email="",
                    profile_url=profile_url,
                    mentor_type=mentor_type,
                )
            )

    return mentors


def parse_detail(detail_html: str, mentor: Mentor) -> Mentor:
    """
    解析详情页。

    姓名不从详情页猜，直接沿用列表页 mentor.name。
    详情页只负责补充 title/email。
    """
    tree = HTMLParser(detail_html)
    page_text = tree.body.text(separator="\n", strip=True) if tree.body else tree.text(separator="\n", strip=True)

    def get_email() -> str:
        emails = re.findall(
            r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
            page_text,
        )
        return emails[0] if emails else ""

    def get_title() -> str:
        title_words = [
            "教授",
            "副教授",
            "讲师",
            "研究员",
            "副研究员",
            "助理研究员",
            "博士生导师",
            "硕士生导师",
            "博导",
            "硕导",
        ]

        compact_text = clean_text(page_text)

        # 优先在姓名附近找职称
        name_pos = compact_text.find(mentor.name)
        if name_pos != -1:
            near_text = compact_text[name_pos:name_pos + 80]
            found = [t for t in title_words if t in near_text]
            if found:
                result = []
                for t in found:
                    if t not in result:
                        result.append(t)
                return "，".join(result)

        # 兜底：找“职称：教授”这种格式
        m = re.search(r"(?:职称|专业技术职务)[:：]?\s*([\u4e00-\u9fff]{2,8})", page_text)
        if m:
            return clean_text(m.group(1))

        return ""

    mentor.email = get_email()
    mentor.title = get_title()
    return mentor


def main():
    print("Fetching list page...")
    html = fetch(start_url)

    print("Parsing list page...")
    mentors = parse_list(html)
    print(f"Found {len(mentors)} profiles")

    results = []

    for i, mentor in enumerate(mentors, start=1):
        print(f"[{i}/{len(mentors)}] {mentor.name} {mentor.profile_url}")

        try:
            detail_html = fetch(mentor.profile_url)
            mentor = parse_detail(detail_html, mentor)
            results.append(asdict(mentor))
            time.sleep(0.2)

        except httpx.HTTPStatusError as e:
            print(f"⚠️ 状态码异常 {e.response.status_code}，跳过 {mentor.profile_url}")
            results.append(asdict(mentor))
            continue

        except httpx.TransportError as e:
            print(f"⚠️ 网络请求失败，跳过 {mentor.profile_url}，错误：{str(e)}")
            results.append(asdict(mentor))
            continue

        except Exception as e:
            print(f"⚠️ 未知异常，跳过 {mentor.profile_url}，错误：{str(e)}")
            results.append(asdict(mentor))
            continue

    with open("../../data/teachers.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print("Done -> teachers.json")


if __name__ == "__main__":
    main()