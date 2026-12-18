"""Identity grouping for reader-facing reports and investigation tasks."""
from collections import defaultdict
import re
from urllib.parse import urlsplit


def identifier(value):
    return str(value or '').rstrip('/').rsplit('/', 1)[-1].casefold()


def excluded_author(author, identity, config):
    person = identity.get('person') or config.get('scholar', {})
    excluded = {identifier(value) for value in [identity.get('author_id'), person.get('openalex_id'),
                person.get('s2_id'), person.get('orcid'), *config.get('identity_exclude_author_ids', [])] if value}
    return any(identifier(author.get(field)) in excluded for field in ('id', 'orcid'))


def author_profile(author):
    value = author.get('id') or ''
    key = identifier(value)
    if re.fullmatch(r'a\d+', key):
        return 'https://openalex.org/authors/' + key.upper()
    if re.fullmatch(r'\d+', key):
        return 'https://www.semanticscholar.org/author/' + key
    if urlsplit(value).scheme == 'https':
        return value
    orcid = identifier(author.get('orcid'))
    if re.fullmatch(r'\d{4}-\d{4}-\d{4}-\d{3}[\dx]', orcid):
        return 'https://orcid.org/' + orcid.upper()
    return ''


def scholar_index(results, table, config):
    """Reuse accepted identities only where the actual citation has the same ID or ORCID."""
    scholars = {}
    membership = defaultdict(set)
    known = {}
    for pair in table['pairs']:
        record = pair['approved'].get('identity')
        for evidence in record['evidence'] if record else ():
            author = evidence['author']
            if excluded_author(author, results['identity'], config):
                continue
            ids = {identifier(author.get(field)) for field in ('id', 'orcid')} - {''}
            matches = {known[v] for v in ids if v in known}
            key = min(matches) if matches else (author.get("id") or author.get("orcid") or
                                                author["name"].casefold() + "|" + evidence["source_url"])
            entry = scholars.setdefault(key, {'author': author, 'evidence': {}, 'pairs': set()})
            for match in matches - {key}:
                previous = scholars.pop(match)
                entry["evidence"].update(previous["evidence"])
                entry["pairs"].update(previous["pairs"])
                for value, owner in list(known.items()):
                    if owner == match:
                        known[value] = key
            for value in ids:
                known[value] = key
            entry['evidence'][evidence['id']] = evidence
            entry['pairs'].add(pair['id'])
    for key, entry in scholars.items():
        for pair_id in entry["pairs"]:
            membership[pair_id].add(key)
    for pair in table['pairs']:
        for author in pair['citing']['authors']:
            if excluded_author(author, results['identity'], config):
                continue
            keys = {known[v] for field in ('id', 'orcid') if (v := identifier(author.get(field))) in known}
            for key in keys:
                scholars[key]['pairs'].add(pair['id'])
                membership[pair['id']].add(key)
    return scholars, membership
