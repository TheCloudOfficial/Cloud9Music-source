"""Read a private Serato DJ 4 library snapshot: as a rekordbox XML envelope, or as a Library."""
import math
import re
import sqlite3
import struct
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from .model import (REKORDBOX_COLORS, Library, Playlist, Track, grid_problem, nearest_rekordbox_color,
                    selected_branches, selected_tracks, serato_color_rgb, serato_date, with_song_counts)
from .safety import SyncError, cloud_only, file_stamp
from .serato_library import check_integrity, track_path, validate
from .tags import SUPPORTED, decode_markers, read_tags

INVALID_XML = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
FORWARD_FOLDER = re.compile(r'Rekordbox Sync(?: · \d{4}-\d{2}-\d{2})?(?: \[__root__\]| \(\d+\))?', re.IGNORECASE)
CLOUD_MESSAGE = 'In the cloud, not on this Mac. Download the file to this Mac, then check again: {path}'


def clean(text):
    return INVALID_XML.sub('', str(text))


def asset_display_name(asset):
    return ' - '.join(part for part in (asset['artist'], asset['name']) if part) or asset['file_name']


def field_attributes(color_rgb, track_number, disc_number, grouping, lose):
    attrs = {}
    label, exact = nearest_rekordbox_color(color_rgb)
    if label:
        attrs['Colour'] = '0x' + REKORDBOX_COLORS[label]
        if not exact:
            lose('color', 'Color approximated to the nearest rekordbox color')
    for key, value in (('TrackNumber', track_number), ('DiscNumber', disc_number)):
        digits = re.match(r'\s*([0-9]+)', str(value))
        number = digits.group(1).lstrip('0') if digits else ''
        if number and len(number) <= 10 and int(number) <= 2147483647:
            attrs[key] = number
    if grouping:
        attrs['Grouping'] = clean(grouping)
    return attrs


def append_markers(track, tags):
    payload = tags.get('Serato Markers2')
    if not payload and tags.get('Serato Markers_'):
        raise SyncError('Legacy Serato DJ cue tags require review')
    issues = []
    for kind, data in decode_markers(payload) if payload else ():
        if kind == 'CUE':
            if len(data) < 13:
                issues.append('Truncated cue skipped')
                continue
            if data[1] >= 8:
                issues.append('Unsupported hot cue slot skipped')
                continue
            position = struct.unpack_from('>I', data, 2)[0]
            attributes = {'Type': '0', 'Start': str(position / 1000), 'Num': str(data[1])}
            color, label = data[7:10], data[12:]
        elif kind == 'LOOP':
            if len(data) < 21:
                issues.append('Truncated loop skipped')
                continue
            if data[1] >= 8:
                issues.append('Unsupported saved loop slot skipped')
                continue
            start, end = struct.unpack_from('>II', data, 2)
            if end <= start:
                issues.append('Invalid loop end skipped')
                continue
            attributes = {'Type': '4', 'Start': str(start / 1000), 'End': str(end / 1000), 'Num': '-1'}
            color, label = data[15:18], data[20:]
            # Some earlier writers inserted one extra zero before the label.
            if label.startswith(b'\0') and len(label) > 1:
                label = label[1:]
            if data[19]:
                issues.append('Saved loop lock is not represented in rekordbox XML')
        elif kind == 'BPMLOCK':
            if data and any(data):
                issues.append('Beatgrid lock is not represented in rekordbox XML')
            continue
        elif kind == 'FLIP':
            issues.append('Serato Flip performances are not represented in rekordbox XML')
            continue
        else:
            continue
        if b'\0' not in label:
            issues.append(f'Unterminated {kind.lower()} label skipped')
            continue
        attributes['Name'] = clean(label.split(b'\0', 1)[0].decode('utf-8', errors='replace'))
        attributes.update(zip(('Red', 'Green', 'Blue'), map(str, color)))
        ET.SubElement(track, 'POSITION_MARK', attributes)
    return issues


def append_grid(track, payload):
    count = struct.unpack_from('>I', payload, 2)[0] if len(payload) >= 6 else 0
    if payload[:2] != b'\x01\0' or not count or len(payload) != 7 + count * 8:
        raise SyncError('Unsupported Serato beatgrid')
    beat = 0
    for index in range(count):
        offset = 6 + index * 8
        start = struct.unpack_from('>f', payload, offset)[0]
        beats = 0
        if index + 1 < count:
            beats, end = struct.unpack_from('>If', payload, offset + 4)
            if not end > start:
                raise SyncError('Serato beatgrid positions are out of order')
            bpm = 60 * beats / (end - start)
        else:
            bpm = struct.unpack_from('>f', payload, offset + 4)[0]
        if not math.isfinite(start) or start < 0 or not math.isfinite(bpm) or bpm <= 0:
            raise SyncError('Invalid Serato beatgrid')
        ET.SubElement(track, 'TEMPO', Inizio=str(start), Bpm=str(bpm), Metro='4/4', Battito=str(beat % 4 + 1))
        beat += beats


def crate_tree(conn, managed_ids, check_cancel):
    space, root = validate(conn)
    children = defaultdict(list)
    for row in conn.execute('select * from container where space_id=? and id<>? order by list_order,id', (space, root)):
        check_cancel()
        if row['id'] in managed_ids or FORWARD_FOLDER.fullmatch(row['name'].strip()):
            continue
        children[row['parent_id']].append(row)
    choices = []
    pending = list(reversed(children[root]))
    while pending:
        crate = pending.pop()
        check_cancel()
        cid = crate['id']
        choices.append({'id': str(cid), 'parent': str(crate['parent_id']), 'name': crate['name'],
                        'folder': bool(children[cid])})
        pending.extend(reversed(children[cid]))
    return space, root, children, choices


def crate_catalog(snapshot_path, managed_ids, check_cancel):
    conn = sqlite3.connect(snapshot_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('pragma query_only=ON')
        space, *_, choices = crate_tree(conn, managed_ids, check_cancel)
        return with_song_counts(choices, {str(crate): songs for crate, songs in conn.execute('''
            select ca.container_id, count(*) from container_asset ca
            join space_asset sa on sa.id=ca.space_asset_id
            join asset a on a.id=sa.asset_id
            where sa.space_id=? and a.type='audio' group by ca.container_id''', (space,))})
    finally:
        conn.close()


def track_rows(conn, space):
    return list(conn.execute('''select a.* from asset a
        where a.type='audio' and exists (select 1 from space_asset sa where sa.asset_id=a.id and sa.space_id=?)
        order by a.id''', (space,)))


def track_choices(assets):
    return [{'id': str(a['id']), 'name': a['name'] or a['file_name'] or 'Untitled',
             'artist': a['artist'] or '', 'parent': 'root', 'folder': False} for a in assets]


def track_catalog(snapshot_path):
    conn = sqlite3.connect(snapshot_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('pragma query_only=ON')
        space, _ = validate(conn)
        return track_choices(track_rows(conn, space))
    finally:
        conn.close()


def make_export(snapshot_path, sync_date, managed_ids, check_cancel, selected=None, library_path=None,
                read_cached_tags=None, excluded=(), track_ids=None, mode=None, include_all_tracks=False, losses=None,
                names=None, *, app_version=''):
    conn = sqlite3.connect(snapshot_path)
    conn.row_factory = sqlite3.Row
    try:
        track_mode = track_ids is not None and mode != 'library'
        selected_assets = []
        all_assets = []
        space, root, children, choices = crate_tree(conn, managed_ids, check_cancel)
        if track_mode or track_ids or include_all_tracks:
            all_assets = track_rows(conn, space)
        if track_mode or track_ids:
            track_options = track_choices(all_assets)
            requested = selected_tracks(track_options, track_ids)
            by_id = {str(a['id']): a for a in all_assets}
            selected_assets = [by_id[tid] for tid in requested]
        if track_mode:
            choices = track_options
        check_integrity(conn)
        included, tracks_included = (None, None)
        if not track_mode and (selected is not None or excluded):
            included, tracks_included = selected_branches(choices, selected, excluded,
                                                          allow_empty=bool(track_ids) or include_all_tracks)
        assets = defaultdict(list)
        for row in ([] if track_mode else conn.execute('''
            select ca.container_id, a.* from container_asset ca
            join space_asset sa on sa.id=ca.space_asset_id
            join asset a on a.id=sa.asset_id
            where sa.space_id=? order by ca.container_id,ca.list_order,ca.id
        ''', (space,))):
            if tracks_included is None or str(row['container_id']) in tracks_included:
                assets[row['container_id']].append(row)
    finally:
        conn.close()

    title = f'Serato Sync · {sync_date}'
    xml = ET.Element('DJ_PLAYLISTS', Version='1.0.0')
    ET.SubElement(xml, 'PRODUCT', Name='Cloud9Music', Version=app_version, Company='')
    collection = ET.SubElement(xml, 'COLLECTION')
    top = ET.SubElement(ET.SubElement(xml, 'PLAYLISTS'), 'NODE', Type='0', Name='ROOT', Count='1')
    destination = ET.SubElement(top, 'NODE', Type='0', Name=title)
    media, track_ids, warnings, crates = {}, {}, [], []
    paths = {}
    omitted = set()

    def warning(code, message, ident, path):
        warnings.append({'code': code, 'track': ident, 'message': message, 'path': str(path)})

    def include_track(asset):
        check_cancel()
        ident = str(asset['id'])
        if ident in track_ids:
            return track_ids[ident]
        track_ids[ident] = None
        path = track_path(asset['portable_id'], library_path or snapshot_path)
        in_cloud = False
        try:
            info = path.stat()
            in_cloud = path.is_file() and cloud_only(info)
            stamp = file_stamp(path) if path.is_file() and info.st_size and not in_cloud else None
        except OSError:
            stamp = None
        if asset['type'] != 'audio' or not stamp or path.suffix.lower() not in SUPPORTED:
            if in_cloud:
                warning('cloud_placeholder', CLOUD_MESSAGE.format(path=path), ident, path)
            else:
                warning('reverse_skipped', f'Unavailable or unsupported Serato DJ file: {path}', ident, path)
            omitted.add(ident)
            return None
        key = str(path.resolve())
        if key in paths:
            track_ids[ident] = paths[key]
            return paths[key]
        paths[key] = ident
        media[str(path)] = stamp
        track_ids[ident] = ident
        fields = {'Name': 'name', 'Artist': 'artist', 'Album': 'album', 'Genre': 'genre', 'Composer': 'composer',
                  'Comments': 'comments', 'Tonality': 'key', 'Label': 'label', 'Remixer': 'remixer',
                  'AverageBpm': 'bpm', 'TotalTime': 'length_sec', 'PlayCount': 'dj_play_count'}
        attrs = {key: clean(asset[field]) for key, field in fields.items() if asset[field] is not None}
        keys = asset.keys()
        attrs.update(field_attributes(
            serato_color_rgb(asset['color']) if 'color' in keys else '',
            asset['track_number'] if 'track_number' in keys else '',
            asset['part_of_set'] if 'part_of_set' in keys else '',
            asset['grouping'] if 'grouping' in keys else '',
            lambda field, reason: losses is not None and losses.append(
                {'field': field, 'reason': reason, 'track': ident})))
        if names is not None:
            names[ident] = asset
        if losses is not None:
            losses.append({'field': 'gain', 'reason': 'Cloud9Music does not carry gain', 'track': ident})
        added = serato_date(asset['time_added']) if 'time_added' in keys else ''
        if added:
            attrs['DateAdded'] = added
        if asset['year'] and asset['year'].isdigit():
            attrs['Year'] = asset['year']
        if asset['rating'] is not None:
            attrs['Rating'] = str(round(asset['rating'] * 255))
        attrs.update(TrackID=ident, Size=str(info.st_size),
                     Location=path.as_uri().replace('file:///', 'file://localhost/', 1))
        entry = ET.SubElement(collection, 'TRACK', attrs)
        try:
            tags = read_cached_tags(path, stamp) if read_cached_tags else read_tags(path)
        except (ValueError, OSError, SyncError) as error:
            warning('tag_read', f'{path.name}: {error}', ident, path)
            return ident
        except Exception as error:
            warning('tag_read', f'{path.name}: {type(error).__name__}', ident, path)
            return ident
        if file_stamp(path) != stamp:
            raise SyncError(f'Music changed during export preview: {path}')
        for code, translate, data in (('cue_mapping', append_markers, tags),
                                      ('grid_read', append_grid, tags.get('Serato BeatGrid'))):
            if not data:
                continue
            scratch = ET.Element('track')
            try:
                issues = translate(scratch, data)
            except (SyncError, ValueError, struct.error) as error:
                message = f'{path.name}: {error}'
                warning(code, grid_problem(message) if code == 'grid_read' else message, ident, path)
            else:
                for issue in issues or ():
                    warning(code, f'{path.name}: {issue}', ident, path)
                # rekordbox XML expects TEMPO before POSITION_MARK.
                if code == 'grid_read':
                    entry[:0] = list(scratch)
                else:
                    entry.extend(scratch)
        return ident

    def unique_name(name, used):
        candidate, suffix = name, 2
        while candidate.casefold() in used:
            candidate = f'{name} ({suffix})'
            suffix += 1
        used.add(candidate.casefold())
        return candidate

    def walk(parent, parent_id, ancestry):
        used = set()
        if parent is destination:
            used = {'all tracks', 'tracks'} if selected_assets else {'all tracks'}
        for crate in children[parent_id]:
            check_cancel()
            cid = crate['id']
            if included is not None and str(cid) not in included:
                continue
            if cid in ancestry:
                raise SyncError('Serato DJ crate hierarchy contains a cycle')
            name = unique_name(clean(crate['name']) or 'Untitled', used)
            wanted = tracks_included is None or str(cid) in tracks_included
            members = [include_track(a) for a in assets[cid]] if wanted else []
            tracks = [track for track in members if track is not None]
            has_children = any(included is None or str(child['id']) in included for child in children[cid])
            item = ET.SubElement(parent, 'NODE', Type='0', Name=name) if has_children else parent
            if members or not has_children:
                playlist = ET.SubElement(item, 'NODE', Type='1', Name=name, Entries=str(len(tracks)), KeyType='0')
                for track in tracks:
                    ET.SubElement(playlist, 'TRACK', Key=track)
            if has_children:
                walk(item, cid, ancestry | {cid})
                # A Serato crate can have tracks and subcrates. XML uses a child playlist for its own tracks.
                if members:
                    item[0].set('Name', unique_name(name, {n.get('Name').casefold() for n in item[1:]}))
                item.set('Count', str(len(item)))
            crates.append({'id': str(cid), 'parent': str(parent_id), 'name': name, 'folder': has_children,
                           'tracks': len(members), 'transferred': len(tracks), 'skipped': members.count(None),
                           **({'own_playlist_name': item[0].get('Name')} if has_children and members else {})})
    if not track_mode:
        walk(destination, root, {root})
    if selected_assets:
        members = [include_track(asset) for asset in selected_assets]
        transferred = [tid for tid in members if tid is not None]
        playlist = ET.SubElement(destination, 'NODE', Type='1', Name='Tracks', Entries=str(len(transferred)),
                                 KeyType='0')
        for tid in transferred:
            ET.SubElement(playlist, 'TRACK', Key=tid)
        crates.append({'id': '__tracks__', 'parent': 'root', 'name': 'Tracks', 'folder': False,
                       'tracks': len(members), 'transferred': len(transferred), 'skipped': members.count(None)})
    if include_all_tracks and not track_mode:
        for asset in all_assets:
            include_track(asset)
    transferred = list(dict.fromkeys(tid for tid in track_ids.values() if tid is not None))
    playlist = ET.SubElement(destination, 'NODE', Type='1', Name='All Tracks', Entries=str(len(transferred)),
                             KeyType='0')
    for tid in transferred:
        ET.SubElement(playlist, 'TRACK', Key=tid)
    crates.append({'id': '__all_tracks__', 'parent': 'root', 'name': 'All Tracks', 'folder': False,
                   'tracks': len(transferred) + len(omitted), 'transferred': len(transferred), 'skipped': len(omitted)})
    destination.set('Count', str(len(destination)))
    collection.set('Entries', str(len(collection)))
    return (ET.tostring(xml, encoding='utf-8', xml_declaration=True), title, crates, warnings, media, len(omitted),
            choices)


def read_crates(snapshot_path, selected, library_path, *, managed_ids=()) -> Library:
    conn = sqlite3.connect(snapshot_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('pragma query_only=ON')
        space, _, children, choices = crate_tree(conn, set(managed_ids), lambda: None)
        check_integrity(conn)
        included, with_tracks = selected_branches(choices, selected)
        library = Library(choices=choices)
        for order, crate in enumerate(row for row in choices if row['id'] in included):
            parent = crate['parent'] if crate['parent'] in included else 'root'
            folder = bool(children[int(crate['id'])])
            library.playlists.append(Playlist(crate['id'], crate['name'], parent, order, folder))
        playlists = {playlist.id: playlist for playlist in library.playlists}
        for row in conn.execute('''
                select ca.container_id, a.* from container_asset ca
                join space_asset sa on sa.id=ca.space_asset_id
                join asset a on a.id=sa.asset_id
                where sa.space_id=? and a.type='audio' order by ca.container_id,ca.list_order,ca.id''', (space,)):
            crate = str(row['container_id'])
            if crate not in with_tracks:
                continue
            ident = str(row['id'])
            if ident not in library.tracks:
                library.tracks[ident] = Track(
                    ident, str(track_path(row['portable_id'], library_path)) if row['portable_id'] else '',
                    title=row['name'] or row['file_name'] or '', artist=row['artist'] or '',
                    duration=row['length_sec'] or (row['length_ms'] or 0) / 1000)
            playlists[crate].tracks.append(ident)
        return library
    finally:
        conn.close()
