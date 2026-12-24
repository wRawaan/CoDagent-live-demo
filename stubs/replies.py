def normalize_language(language) -> str:
    return "english" if str(language).strip().lower() == "english" else "hinglish"


def rupees(amount: int) -> str:
    digits = str(abs(int(amount)))
    if len(digits) > 3:
        head, tail, groups = digits[:-3], digits[-3:], []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    return f"{'-' if amount < 0 else ''}\u20b9{digits}"
