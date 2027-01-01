"""Append missing Keep workouts to one pinned database. No public artifacts."""
import calendar
from datetime import datetime, timedelta, timezone
import json
import os
import re
import time
import urllib.error
import urllib.request

from readonly_diagnostic.diagnostic import TLSJSONTransport, ReadOnlyAPI, diagnose, normalized_id

TZ = timezone(timedelta(hours=8))
NOTION = 'https://api.notion.com/v1/'


def require(ok):
    if not ok:
        raise ValueError('validation failed')


def periods(dt):
    d = dt.date()
    mon = d - timedelta(days=d.weekday())
    year, week, _ = d.isocalendar()
    return {
        '年': (str(d.year), d.replace(month=1, day=1), d.replace(month=12, day=31)),
        '月': (d.strftime('%Y年%m月'), d.replace(day=1), d.replace(day=calendar.monthrange(d.year, d.month)[1])),
        '周': (f'{year}年第{week}周', mon, mon + timedelta(days=6)),
        '日': (d.strftime('%Y年%m月%d日'), d, None),
        '全部': ('全部', None, None),
    }


def text(value, kind='rich_text'):
    return {kind: [{'text': {'content': value}}]}


def ids(rows):
    return {''.join(v['plain_text'] for v in r['properties']['Id']['rich_text']) for r in rows}


class Sync:
    def __init__(self):
        self.db = normalized_id(os.environ['NOTION_WORKOUT_DATABASE_ID'])
        self.transport = TLSJSONTransport(self.db)
        self.nh = {'Authorization': 'Bearer ' + os.environ['NOTION_TOKEN'], 'Notion-Version': '2022-06-28'}
        self.cache = {}
        self.rows = set()
        self.logs = {}
        self.doubtful = set()
        self.stage = 'preflight'
        self.written = 0

    def observe(self, method, url, payload, headers):
        data = self.transport(method, url, payload, headers)
        if url.startswith(NOTION):
            if method == 'GET':
                self.props = data['properties']
            else:
                self.rows.update(ids(data['results']))
        elif method == 'POST':
            self.auth = {'Authorization': 'Bearer ' + data['data']['token']}
        else:
            for record in data['data']['records']:
                for log in record['logs']:
                    if log['type'] == 'stats':
                        stats = log['stats']
                        self.logs[stats['id']] = stats
                        if stats.get('isDoubtful'):
                            self.doubtful.add(stats['id'])
        return data

    def request(self, url, body=None):
        notion = url.startswith(NOTION)
        headers = dict(self.nh if notion else self.auth)
        if body is not None:
            require(notion)
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(url, headers=headers, data=None if body is None else json.dumps(body).encode())
        for attempt in range(4):
            time.sleep(0.38)
            try:
                with self.transport.opener.open(req, timeout=30) as resp:
                    require(resp.geturl() == url and resp.status == 200)
                    return json.load(resp)
            except urllib.error.HTTPError as e:
                if e.code != 429 or attempt == 3:
                    self.stage += '_http_' + str(e.code)
                    raise
                time.sleep(min(60, int(e.headers.get('Retry-After', '5'))))

    def find(self, db, field, kind, value):
        return self.request(NOTION + 'databases/' + db + '/query', {
            'filter': {'property': field, kind: {'equals': value}}, 'page_size': 2})['results']

    def create(self, db, props):
        return self.request(NOTION + 'pages', {'parent': {'database_id': db}, 'properties': props,
            'icon': {'type': 'emoji', 'emoji': '🏃'}})['id']

    def relation(self, field, name, start=None, end=None):
        db = normalized_id(self.props[field]['relation']['database_id'])
        if (db, name) not in self.cache:
            rows = self.find(db, '标题', 'title', name)
            require(len(rows) <= 1)
            if rows:
                page = rows[0]['id']
            else:
                props = {'标题': text(name, 'title')}
                if start:
                    props['日期'] = {'date': {'start': start.isoformat(), 'end': end.isoformat() if end else None}}
                page = self.create(db, props)
            self.cache[db, name] = page
        return {'id': self.cache[db, name]}

    def detail(self, key):
        log = self.logs[key]
        kind = log['type']
        require(re.fullmatch('[a-zA-Z0-9_-]+', kind) and re.fullmatch('[a-zA-Z0-9_:-]+', key))
        data = self.request(f'https://api.gotokeep.com/pd/v3/{kind}log/{key}')['data']
        require(data['id'] == key and data['endTime'] >= data['startTime'] > 0 and log['name'])
        start, end = [datetime.fromtimestamp(data[k] / 1000, TZ) for k in ('startTime','endTime')]
        props = {'Id': text(key), '标题': text(log['name'], 'title'),
                 '开始时间': {'date': {'start': start.isoformat()}}, '结束时间': {'date': {'start': end.isoformat()}}}
        hr = data.get('heartRate') or {}
        for name, val in [('运动时长', data.get('duration')), ('消耗热量', data.get('calorie')),
                          ('距离', data.get('distance')), ('平均配速', data.get('averagePace')),
                          ('平均心率', hr.get('averageHeartRate')), ('最大心率', hr.get('maxHeartRate'))]:
            if type(val) in (float, int):
                props[name] = {'number': val}
        types = [log['name']]
        sport = {'running':'跑步', 'cycling':'骑行', 'hiking':'步行'}.get(kind)
        if sport and sport not in types:
            types.append(sport)
        return key, start, props, types

    def append(self, key, start, props, types):
        self.stage = 'check_id'
        if self.find(self.db, 'Id', 'rich_text', key):
            return
        self.stage = 'periods'
        for field, args in periods(start).items():
            props[field] = {'relation': [self.relation(field, *args)]}
        self.stage = 'type'
        props['运动类型'] = {'relation': [self.relation('运动类型', t) for t in types]}
        self.stage = 'append'
        page = self.create(self.db, props)
        self.stage = 'verify'
        saved = self.request(NOTION + 'pages/' + normalized_id(page))
        require(ids([saved]) == {key})
        for field in ('年','月','周','日','全部','运动类型'):
            require({normalized_id(x['id']) for x in saved['properties'][field]['relation']} ==
                    {normalized_id(x['id']) for x in props[field]['relation']})
        self.written += 1

    def run(self, apply):
        env = os.environ
        api = ReadOnlyAPI(self.observe, self.db, env['NOTION_PAGE'])
        api.expected_block_id = normalized_id(env['NOTION_WORKOUT_PARENT_BLOCK_ID'])
        audit = diagnose(api, env['KEEP_MOBILE'], env['KEEP_PASSWORD'], env['NOTION_TOKEN'], env.get('COUNTRY_CODE') or '86')
        require(audit['status'] == 'complete')
        missing = set(self.logs) - self.rows - self.doubtful
        self.stage = 'check_scope'
        require(len(missing) == audit['candidate_non_doubtful_count'] and len(missing) <= 50)
        require(bool(self.rows.intersection(self.logs)))
        for field in ('年','月','周','日','全部','运动类型'):
            normalized_id(self.props[field]['relation']['database_id'])
        self.stage = 'detail'
        plan = [self.detail(k) for k in sorted(missing)]
        if apply:
            for item in plan:
                self.append(*item)
        self.stage = 'complete'
        return len(plan)


if __name__ == '__main__':
    sync = None
    try:
        sync = Sync()
        count = sync.run(os.environ.get('APPLY') == 'true')
        print('sync_result complete candidates=%d verified=%d' % (count, sync.written))
    except Exception:
        print('sync_result stopped stage=' + (sync.stage if sync else 'configuration'))
        raise SystemExit(1) from None
