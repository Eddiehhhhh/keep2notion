"""Safe manual entrypoint, requires private fixed target configuration.
Never reads .env or imports upstream modules.
"""
import os

if __name__ == '__main__':
    # This process handles private responses. Expose only the exit status,
    # including on warnings, unhandled exceptions and interpreter shutdown.
    with open(os.devnull, 'wb') as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)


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
            elif owner.get('type') == 'page_id' and normalized_id(owner['page_id']) != normalized_id(parent):
                stage = 'parent_mismatch'
        return data
    api = ReadOnlyAPI(observed, target, parent)
    api.expected_block_id = os.environ.get('NOTION_WORKOUT_PARENT_BLOCK_ID')
    result = diagnose(api, config['KEEP_MOBILE'], config['KEEP_PASSWORD'], config['NOTION_TOKEN'],
                    os.environ.get('COUNTRY_CODE') or '86')
    if result['status'] != 'complete':
        result['stage'] = stage
    return result

if __name__ == '__main__':
    raise SystemExit(0 if run().get('status') == 'complete' else 1)
