"""Pure Cloudflare task wire adapter. No network, credentials, ledger or launch authority."""
import json
import math
import re

MODEL = '@cf/openai/gpt-oss-120b'
MAX_REQUEST = 4096
MAX_RESPONSE = 65536
ID = re.compile(r'[A-Za-z0-9_-]{1,64}')
REASONS = frozenset(('provider_error', 'model_mismatch', 'unexpected_choices',
                     'output_limit', 'unexpected_finish', 'non_answer',
                     'empty_answer', 'answer_too_large'))


def encode_task(task_id, prompt):
    """Encode already-authorised text; this function does not authorise a task."""
    if not isinstance(task_id, str) or not ID.fullmatch(task_id):
        raise ValueError('invalid task id')
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError('invalid prompt')
    # Match JavaScript's UTF-16 code-unit limit, not Python's code-point count.
    if len(prompt.encode('utf-16-le')) > 4000:
        raise ValueError('prompt too long')
    raw = json.dumps({'id': task_id, 'prompt': prompt}, ensure_ascii=False,
                     separators=(',', ':')).encode('utf-8')
    if len(raw) > MAX_REQUEST:
        raise ValueError('request too large')
    return raw


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate key')
        obj[key] = value
    return obj


def _usage(obj):
    if not isinstance(obj, dict) or set(obj) != {'prompt_tokens', 'completion_tokens', 'neurons'}:
        raise ValueError('usage missing or invalid')
    for key, val in obj.items():
        if type(val) not in (int, float) or not 0 <= val <= 10**12 or not math.isfinite(val):
            raise ValueError('invalid usage')
        if key != 'neurons' and type(val) is not int:
            raise ValueError('invalid token count')
    return dict(obj)


def decode_result(task_id, http_status, raw):
    """Validate a bounded HTTP result. No retry, execution or publication authority.

    The caller must bound the stream before calling, reserve quota and commit
    results in the existing durable broker. An uncertain result is not replayable.
    """
    if not isinstance(task_id, str) or not ID.fullmatch(task_id):
        raise ValueError('invalid task id')
    def unknown(reason):
        return {'id': task_id, 'status': 'unknown', 'reason': reason, 'retry': False}
    if type(raw) is not bytes or len(raw) > MAX_RESPONSE:
        return unknown('response_size')
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
        if not isinstance(data, dict) or data.get('id') != task_id:
            return unknown('correlation')
        if http_status == 200 and data.get('status') == 'complete':
            if set(data) != {'id', 'status', 'model', 'answer', 'usage'} or data['model'] != MODEL:
                return unknown('response_contract')
            answer = data['answer']
            if not isinstance(answer, str) or not answer.strip() or len(answer.encode('utf-16-le')) > 16384:
                return unknown('response_contract')
            return {'id': task_id, 'status': 'complete', 'model': MODEL,
                    'answer': answer, 'usage': _usage(data['usage']), 'retry': False}
        if http_status == 502 and data.get('status') == 'unverified_response' and data.get('retry') is False:
            reason = data.get('reason')
            if isinstance(reason, str) and reason in REASONS:
                result = unknown(reason)
                try:
                    result['usage'] = _usage(data.get('usage'))
                except ValueError:
                    pass
                return result
        return unknown('unconfirmed')
    except (ValueError, TypeError, RecursionError, OverflowError):
        return unknown('invalid_response')
