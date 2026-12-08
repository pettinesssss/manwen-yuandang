"""造出来的训练页只有一部分词算数（ql_train.jsonl 的 spans）：哪些词元参加算损失。单独一个文件，测试不用装 PyTorch。"""


def token_mask(text, offsets, spans):
    """offsets：每个词元在 text 里的起止；spans：算数的字符段。词元里除掉空白以外的字全在同一段里才算数。"""
    out = []
    for a, b in offsets:
        while a < b and text[a].isspace():
            a += 1
        while a < b and text[b - 1].isspace():
            b -= 1
        out.append(a < b and any(s <= a and b <= e for s, e in spans))
    return out
