"""Safe manual entrypoint, requires private fixed target configuration.
Never reads .env or imports upstream modules.
"""
import json
import os

def run():
    # No network until ALL required values and private target identifiers validate.
    from diagnostic import ReadOnlyAPI, TLSJSONTransport, diagnose, normalized_id
    names = ('NOTION_TOKEN', 'NOTION_PAGE', 'NOTION_WORKOUT_DATABASE_ID', 'KEEP_MOBILE', 'KEEP_PASSWORD')
    config = {name: os.environ.get(name, '') for name in names}
    if not all(config.values()):
        return {'status': 'configuration_unavailable'}
    target = config['NOTION_WORKOUT_DATABASE_ID']
    parent = config['NOTION_PAGE']
    normalized_id(target)
    normalized_id(parent)
    transport = TLSJSONTransport(target)
    stage = 'initial'
    def observed(method, url, payload, headers):
        nonlocal stage
        notion = url.startswith('https://api.notion.com/')
        if notion:
            stage = 'metadata' if method == 'GET' else 'target_list'
        else:
            stage = 'source_login' if method == 'POST' else 'source_list'
        try:
            data = transport(method, url, payload, headers)
        except Exception as exc:
            import urllib.error
            cause = exc.__context__
            if isinstance(cause, urllib.error.HTTPError):
                stage += '_http_' + str(int(cause.code))
            else:
                stage += '_transport'
            raise
        stage += '_validation'
        if stage == 'metadata_validation':
            owner = data.get('parent', {})
            if owner.get('type') == 'block_id':
                stage = 'nested_block'
                # A column is the immediate parent. Require its own independent
                # private pin before adapting to the page-only validator.
                block = os.environ.get('NOTION_WORKOUT_PARENT_BLOCK_ID')
                if block and normalized_id(owner['block_id']) == normalized_id(block):
                    data = dict(data, parent={'type':'page_id','page_id':parent})
            elif owner.get('type') == 'page_id' and normalized_id(owner['page_id']) != normalized_id(parent):
                stage = 'parent_mismatch'
        return data
    api = ReadOnlyAPI(observed, target, parent)
    result = diagnose(api, config['KEEP_MOBILE'], config['KEEP_PASSWORD'], config['NOTION_TOKEN'],
                    os.environ.get('COUNTRY_CODE') or '86')
    if result['status'] != 'complete':
        result['stage'] = stage
    return result

if __name__ == '__main__':
    try:
        result = run()
    except BaseException:
        result = {'status': 'incomplete'}
    print(json.dumps(result, separators=(',', ':')))
    raise SystemExit(0 if result.get('status') == 'complete' else 1)
