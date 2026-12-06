"""Pick at most ONE skippable check-in question per day."""
import datetime as dt

from .model import Vault


def pick(vault, date, mark=False):
    """Return a question string, or None. Never more than one per day."""
    v = vault if isinstance(vault, Vault) else Vault(vault)
    if v.has_day(date):
        q, _ = v.load_day(date).checkin()
        if q:
            return None  # today already has its question
    y = date - dt.timedelta(days=1)
    if not v.has_day(y):
        return None
    prev = v.load_day(y)
    # 1) biggest overrun among finished blocks with actuals
    worst = None
    for b in prev.blocks:
        if b.status == "done" and b.actual:
            over = (b.actual[1] - b.actual[0]) - b.duration
            if over >= 15 and (worst is None or over > worst[0]):
                worst = (over, b)
    if worst:
        q = f"'{worst[1].title}' took {worst[0]} min longer than planned yesterday. Is that the new normal?"
        from . import learning
        if learning.Settings(v).on("reasons"):
            q += " (If you like: what got in the way? interrupted / underestimated / started late / tired / other)"
        return q
    from . import coach
    cq = coach.checkin_question(v, date, mark=mark)
    if cq:
        return cq
    # 2) planned blocks never marked done
    open_blocks = [b for b in prev.blocks if b.status == "planned" and b.tier != "ANCHOR"]
    if open_blocks:
        return f"Did '{open_blocks[0].title}' happen yesterday? (done / skipped / moved)"
    # 3) generic, only if yesterday had no check-in answered
    q, a = prev.checkin()
    if not q:
        return "How did yesterday go? One word is fine."
    return None


def write_question(vault_path, date):
    v = Vault(vault_path)
    q = pick(v, date, mark=True)
    if not q:
        return None
    day = v.load_day(date)
    day.set_checkin(q)
    day.save(v.day_path(date))
    return q
