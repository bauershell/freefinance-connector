import json
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker

SPEC = json.loads(Path(__file__).with_name('openapi.json').read_text())

def expand(value):
    if isinstance(value, list):
        return [expand(x) for x in value]
    if not isinstance(value, dict):
        return value
    if '$ref' in value:
        target = SPEC
        for key in value['$ref'].split('/')[1:]:
            target = target[key]
        return expand(target)
    result = {k: expand(v) for k,v in value.items()}
    if result.get('type') == 'object':
        result['additionalProperties'] = False
    return result

def validate(name, payload):
    json.dumps(payload, allow_nan=False)
    errors = sorted(Draft202012Validator(expand(SPEC['components']['schemas'][name]),
                                        format_checker=FormatChecker()).iter_errors(payload),
                    key=lambda e: str(list(e.path)))
    if errors:
        # Avoid reflecting values or private invoice text into exception logs.
        e = errors[0]
        raise ValueError('Invalid '+name+' at '+'.'.join(map(str,e.path))+': '+e.validator+' constraint failed.')
