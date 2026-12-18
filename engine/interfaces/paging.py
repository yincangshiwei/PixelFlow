"""大集合按条数和序列化字节双重分段。任何一项装不下时，整次请求失败。"""
from uuid import uuid4

MAX_PAGE_SIZE = 2048


def fit_page(build, limit, check_size):
    if not 1 <= limit <= MAX_PAGE_SIZE:
        raise ValueError(f"每页须为 1–{MAX_PAGE_SIZE} 项")
    while True:
        page = build(limit)
        try:
            check_size(page)
            return page
        except ValueError:
            if limit == 1:
                raise ValueError("单项数据超过协议上限，请缩小分组或精简参数") from None
            limit //= 2


class ResponsePages:
    """每种结果只保留最新一次的未读页。游标随机且一次性，旧请求不能接上新结果。"""

    def __init__(self, *fields):
        self.fields = fields
        self.pending = {}

    def prepare(self, data, limit, check_size):
        self.pending.clear()
        if limit is None:
            check_size(data)
            return data

        # 一个导入结果可同时有新增、跳过和外部引用，按字段顺序分页，保持各组次序。
        fields = [k for k in self.fields if k in data]
        total = sum(len(data[k]) for k in fields)
        offset = 0
        pages = {}
        cursor = None

        def build(size):
            page = data.copy()
            start, stop = offset, offset + size
            for key in fields:
                rows = data[key]
                page[key] = rows[max(0, start):max(0, stop)]
                start -= len(rows)
                stop -= len(rows)
            if offset + size < total:
                page["cursor"] = uuid4().hex
            return page

        # 导入只在所有页均可发送后生效，避免单项过大留下界面看不见的素材。
        while True:
            page = fit_page(build, limit, check_size)
            pages[cursor] = page
            offset += sum(len(page[k]) for k in fields)
            cursor = page.get("cursor")
            if not cursor:
                break
        first = pages.pop(None)
        self.pending = pages
        return first

    def read(self, cursor, check_size):
        page = self.pending.get(cursor)
        if page is None:
            raise ValueError("分页已失效，请重新请求")
        check_size(page)
        return self.pending.pop(cursor)
