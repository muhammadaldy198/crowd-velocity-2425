import sys, json
from collections import deque

P = dict(
    buyers_min=25, age_min=80, age_max=434, rq_min=11.0, rq_max=36.2,
    vel_slots=250, vel_mult=1.8, buyvol_min=2.0, buy_sell_ratio=1.5,
    sell_share_max=0.42, entry_frac=0.25, add_frac=0.12,
    add_price_step=1.03, add_gap=9, max_adds=13, conc_cap=0.85,
    trail=0.23, stop=0.86, hold_max=415, stale_slots=350,
    harvest1=2.0, harvest2=2.8, harvest_frac=0.72,
    brake1=0.25, brake2=0.35, cooldown=308, max_entries=3,
    slippage=4000, entry_chunks=1, add_chunks=1,
    vel60_min=0.0, accel_min=0.0, ub60_min=0, add_gain_min=0.922, add_dip=0.04, add_buy_min=1.0,
)

class Coin:
    __slots__ = ('born','rq','vs','vt','price','peak','buyers','trades',
                 'recent','rq_hist','last','complete','creator','exits','last_exit')
    def __init__(self, slot):
        self.born = slot; self.rq = 0.0; self.vs = 30.0; self.vt = 0.0
        self.price = 0.0; self.peak = 0.0; self.buyers = set()
        self.trades = 0; self.recent = deque(); self.rq_hist = deque()
        self.last = slot; self.complete = False; self.creator = None
        self.exits = 0; self.last_exit = -10**9

class Pos:
    __slots__ = ('since','adds','last_add_slot','last_add_price','peak','stage','pending_buy','pending_sell','sell_since')
    def __init__(self, slot, price):
        self.since = slot; self.adds = 0; self.last_add_slot = slot
        self.last_add_price = price; self.peak = price; self.stage = 0
        self.pending_buy = 0; self.pending_sell = 0; self.sell_since = slot

class Bot:
    def __init__(self, params=None):
        self.p = dict(P)
        if params: self.p.update(params)
        self.coins = {}; self.pos = {}; self.cash = 10.0
        self.holdings = {}; self.peak_eq = 10.0; self.first_slot = None
        self.round_trips = 0; self.seq_orders = 0; self.hello = None

    def coin(self, mint, slot):
        c = self.coins.get(mint)
        if c is None:
            c = Coin(slot); self.coins[mint] = c
        return c

    def on_hello(self, msg):
        self.hello = msg
        cap = msg.get('capital', {}).get('lamports')
        if cap: self.cash = int(cap) / 1e9; self.peak_eq = self.cash

    def ingest(self, ev, slot):
        kind = ev.get('event'); mint = ev.get('mint')
        if not mint: return
        c = self.coin(mint, slot)
        c.last = slot
        if kind == 'CreateEvent':
            c.born = slot; c.creator = ev.get('creator') or ev.get('user')
            vs = ev.get('virtual_sol_reserves') or ev.get('virtual_quote_reserves')
            vt = ev.get('virtual_token_reserves')
            if vs: c.vs = int(vs) / 1e9
            if vt: c.vt = int(vt)
            if c.vt: c.price = c.vs * 1e9 / c.vt
        elif kind == 'CompleteEvent':
            c.complete = True
        elif kind == 'TradeEvent':
            c.trades += 1
            sol = int(ev.get('sol_amount', 0)) / 1e9
            c.rq = int(ev.get('real_sol_reserves', 0)) / 1e9
            c.vs = int(ev.get('virtual_sol_reserves', 0)) / 1e9
            c.vt = int(ev.get('virtual_token_reserves', 0))
            if c.vt > 0 and c.vs > 0:
                c.price = c.vs * 1e9 / c.vt
                if c.price > c.peak: c.peak = c.price
            signed = sol if ev.get('is_buy') else -sol
            if ev.get('is_buy') and ev.get('user'):
                c.buyers.add(ev['user'])
            c.recent.append((slot, signed, ev.get('user')))
            while c.recent and c.recent[0][0] < slot - 1200:
                c.recent.popleft()
            if not c.rq_hist or slot - c.rq_hist[-1][0] >= 25:
                c.rq_hist.append((slot, c.rq))
                while c.rq_hist and c.rq_hist[0][0] < slot - 3000:
                    c.rq_hist.popleft()

    def window(self, c, slot, span):
        buy = sell = 0.0
        for s, v, u in c.recent:
            if s >= slot - span:
                if v > 0: buy += v
                else: sell -= v
        return buy, sell

    def rq_ago(self, c, slot, span):
        old = None
        for s, rq in c.rq_hist:
            if s <= slot - span: old = rq
            else: break
        return old

    def equity(self):
        eq = self.cash
        for mint, h in self.holdings.items():
            c = self.coins.get(mint)
            if c and c.price > 0:
                eq += h['tokens'] * c.price / 1e9 * 0.987
        return eq

    def signal(self, mint, c, slot, loose=False):
        p = self.p
        age = slot - c.born
        if age < p['age_min'] or age > p['age_max']: return 0.0
        if c.complete or c.price <= 0: return 0.0
        if not (p['rq_min'] <= c.rq <= p['rq_max']): return 0.0
        need = 25 if loose else p['buyers_min']
        if len(c.buyers) < need: return 0.0
        if c.exits >= p['max_entries']: return 0.0
        if slot - c.last_exit < p['cooldown']: return 0.0
        buy, sell = self.window(c, slot, p['vel_slots'])
        if buy < p['buyvol_min']: return 0.0
        if sell > 0 and buy / sell < p['buy_sell_ratio']: return 0.0
        if buy + sell > 0 and sell / (buy + sell) > p['sell_share_max']: return 0.0
        old = self.rq_ago(c, slot, p['vel_slots'])
        vel = (c.rq / old) if old and old > 0.2 else 1.0
        if vel < p['vel_mult'] and buy < 2.2 * p['buyvol_min']: return 0.0
        if p['vel60_min'] > 0:
            old60 = self.rq_ago(c, slot, 60)
            vel60 = (c.rq / old60) if old60 and old60 > 0.2 else 1.0
            if vel60 < p['vel60_min']: return 0.0
        if p['accel_min'] > 0 or p['ub60_min'] > 0:
            buy60, _ = self.window(c, slot, 60)
            accel = (buy60 / 60.0) / ((buy - buy60) / 190.0 + 1e-9)
            if accel < p['accel_min']: return 0.0
            ub60 = len(set(u for s, v, u in c.recent if s >= slot - 60 and v > 0 and u))
            if ub60 < p['ub60_min']: return 0.0
        return vel * (1.0 + min(len(c.buyers), 160) / 160.0) * (1.0 + buy / 40.0)

    def order_id(self):
        self.seq_orders += 1
        return 'o%d' % self.seq_orders

    def buy_order(self, mint, sol):
        return {'side': 'buy', 'client_id': self.order_id(), 'mint': mint,
                'quote_lamports': str(int(sol * 1e9)),
                'max_slippage_bps': self.p['slippage']}

    def sell_order(self, mint, tokens):
        return {'side': 'sell', 'client_id': self.order_id(), 'mint': mint,
                'token_amount': str(int(tokens)),
                'max_slippage_bps': self.p['slippage']}

    def on_batch(self, msg):
        slot = int(msg.get('slot', 0))
        if self.first_slot is None: self.first_slot = slot
        for ev in msg.get('events', []):
            self.ingest(ev, slot)
        acct = msg.get('account') or {}
        if acct.get('cash_lamports') is not None:
            self.cash = int(acct['cash_lamports']) / 1e9
        new_hold = {}
        for h in acct.get('positions', []):
            new_hold[h['mint']] = {'tokens': int(h['token_amount']),
                                   'cost': int(h['cost_lamports']) / 1e9}
        for mint in list(self.holdings):
            if mint not in new_hold and mint in self.pos:
                c = self.coins.get(mint)
                if c: c.exits += 1; c.last_exit = slot
                self.round_trips += 1
                del self.pos[mint]
        self.holdings = new_hold
        for mint in self.holdings:
            if mint not in self.pos:
                c = self.coins.get(mint)
                self.pos[mint] = Pos(slot, c.price if c else 0.0)
        for f in msg.get('fills', []):
            ps = self.pos.get(f.get('mint'))
            if ps:
                if f.get('side') == 'buy': ps.pending_buy = max(0, ps.pending_buy - 1)
                else: ps.pending_sell = max(0, ps.pending_sell - 1)
        for mint in list(self.pos):
            if mint not in self.holdings and slot - self.pos[mint].since > 60:
                c = self.coins.get(mint)
                if c: c.last_exit = slot
                del self.pos[mint]
            elif slot - self.pos[mint].last_add_slot > 60:
                self.pos[mint].pending_buy = 0
        eq = self.equity()
        if eq > self.peak_eq: self.peak_eq = eq
        dd = 1.0 - eq / self.peak_eq if self.peak_eq > 0 else 0.0
        p = self.p
        orders = []
        # exits first: they free seats and recycle capital
        for mint in sorted(self.holdings):
            if len(orders) >= 16: break
            c = self.coins.get(mint); h = self.holdings[mint]; ps = self.pos[mint]
            if ps.pending_sell > 0 and slot - ps.since > 0:
                if slot - getattr(ps, 'sell_since', slot) > 60: ps.pending_sell = 0
                else: continue
            if not c or c.price <= 0 or h['tokens'] <= 0: continue
            if c.price > ps.peak: ps.peak = c.price
            avg = h['cost'] * 1e9 / h['tokens'] if h['tokens'] else 0.0
            gain = c.price / avg if avg > 0 else 1.0
            buy_recent, _ = self.window(c, slot, p['stale_slots'])
            full = False; frac = 0.0
            if c.complete: full = True
            elif gain <= p['stop']: full = True
            elif ps.peak > 0 and c.price < ps.peak * (1.0 - p['trail']) and gain > 1.05: full = True
            elif slot - ps.since > p['hold_max']: full = True
            elif slot - ps.since > 700 and buy_recent < 0.4 and gain < 1.35: full = True
            elif ps.stage == 0 and gain >= p['harvest1']:
                frac = p['harvest_frac']; ps.stage = 1
            elif ps.stage == 1 and gain >= p['harvest2']:
                frac = p['harvest_frac']; ps.stage = 2
            if ps.stage == 9: continue
            if full or frac > 0:
                cap_tokens = int(0.0085 * c.rq * 1e9 / c.price) if c.price > 0 else h['tokens']
                chunk = max(1, min(h['tokens'], cap_tokens)) if cap_tokens > 0 else h['tokens']
                if full and chunk * c.price / 1e9 < 0.0008:
                    orders.append(self.sell_order(mint, h['tokens']))
                    ps.pending_sell += 1; ps.sell_since = slot; ps.stage = 9
                    continue
                left = h['tokens'] if full else int(h['tokens'] * frac)
                sent = 0
                while left > 0 and sent < 16 and len(orders) < 16:
                    take = min(left, chunk)
                    orders.append(self.sell_order(mint, take)); ps.pending_sell += 1; ps.sell_since = slot
                    left -= take; sent += 1
        # ladder adds into proven winners
        if dd < p['brake2']:
            for mint in sorted(self.holdings):
                if len(orders) >= 16: break
                c = self.coins.get(mint); h = self.holdings[mint]; ps = self.pos[mint]
                if not c or c.complete or c.price <= 0: continue
                if ps.adds >= p['max_adds'] or ps.pending_buy > 0: continue
                if p['add_dip'] > 0 and c.price > ps.last_add_price: ps.last_add_price = c.price
                if slot - ps.last_add_slot < p['add_gap']: continue
                if p['add_dip'] > 0:
                    if c.price > ps.last_add_price * (1.0 - p['add_dip']): continue
                elif c.price < ps.last_add_price * p['add_price_step']: continue
                avg = h['cost'] * 1e9 / h['tokens'] if h['tokens'] else 0.0
                if avg > 0 and c.price < avg * p['add_gain_min']: continue
                buy, sell = self.window(c, slot, p['vel_slots'])
                if buy < p['add_buy_min'] or (sell > 0 and buy / sell < 1.2): continue
                if h['cost'] >= p['conc_cap'] * eq: continue
                stake = min(0.0085 * c.rq, p['add_frac'] * eq, self.cash * 0.85)
                if dd > p['brake1']: stake *= 0.5
                if stake < 0.02: continue
                orders.append(self.buy_order(mint, stake))
                ps.adds += 1; ps.last_add_slot = slot
                ps.last_add_price = c.price; ps.pending_buy += 1
                self.cash -= stake
        # fresh entries when a seat is free
        seats = 5 - len(self.holdings)
        if seats > 0 and dd < p['brake2'] and len(orders) < 16:
            elapsed = slot - self.first_slot
            loose = elapsed > 40000 and (self.round_trips + len(self.holdings)) < 24
            cands = []
            for mint, c in self.coins.items():
                if mint in self.holdings or mint in self.pos: continue
                s = self.signal(mint, c, slot, loose)
                if s > 0: cands.append((s, mint))
            cands.sort(key=lambda x: (-x[0], x[1]))
            for s, mint in cands[:seats]:
                if len(orders) >= 16: break
                c = self.coins[mint]
                stake = min(0.0085 * c.rq, p['entry_frac'] * eq, self.cash * 0.85)
                if dd > p['brake1']: stake *= 0.5
                if stake < 0.02: continue
                for _ in range(int(p['entry_chunks'])):
                    if len(orders) >= 16: break
                    orders.append(self.buy_order(mint, stake))
                self.pos[mint] = Pos(slot, c.price)
                self.pos[mint].pending_buy = int(p['entry_chunks'])
                self.cash -= stake * int(p['entry_chunks'])
        # prune dead coins to bound memory
        if slot % 5000 < 50:
            for mint in list(self.coins):
                c = self.coins[mint]
                if mint not in self.holdings and slot - c.last > 25000:
                    del self.coins[mint]
        return orders

def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line: continue
        msg = json.loads(line)
        kind = msg.get('type')
        if kind == 'hello':
            bot.on_hello(msg)
        elif kind == 'batch':
            orders = bot.on_batch(msg)
            out.write(json.dumps({'type': 'reply', 'seq': msg.get('seq', 0),
                                  'orders': orders}) + '\n')
            out.flush()
        elif kind == 'done':
            break

if __name__ == '__main__':
    main()
