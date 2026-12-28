"""Serato marker codecs."""
import base64
import errno
import math
import os
import stat
import struct
from pathlib import Path
from uuid import uuid4
from mutagen import MutagenError
from mutagen.id3 import ID3, GEOB, ID3NoHeaderError
from mutagen.wave import WAVE
from mutagen.aiff import AIFF
from mutagen.flac import FLAC
from mutagen.mp4 import MP4, MP4FreeForm, AtomDataType
from .model import effective_color_rgb
from .safety import (SyncError, clone_file, cloud_only, discard_copy, durable_replace, file_stamp, plain_error,
                     stat_stamp)

NAMES=('Serato Markers2','Serato Markers_','Serato BeatGrid','Serato Tempo Map')
MP4_NAMES={'Serato Markers2':'markersv2','Serato Markers_':'markers','Serato BeatGrid':'beatgrid'}
FLAC_NAMES={'Serato Markers2':'SERATO_MARKERS_V2','Serato Markers_':'SERATO_MARKERS',
            'Serato BeatGrid':'SERATO_BEATGRID'}
# From <sys/unistd.h>, for access(2). os.W_OK can't ask whether a file may be deleted.
READ_OK,WRITE_OK,DELETE_OK=1<<9,1<<10,1<<12
READ_DETAILS_OK=1<<15|1<<17|1<<19
SUPPORTED={'.mp3','.aif','.aiff','.wav','.wave','.flac','.m4a','.mp4'}


def b64decode(data):
    data=b''.join(data.split()).rstrip(b'\0=')
    if len(data)%4==1: data+=b'A'
    return base64.b64decode(data+b'='*((-len(data))%4),validate=True)


def b64encode(data, wrap=True):
    value=base64.b64encode(data).rstrip(b'=')
    return b'\n'.join(value[i:i+72] for i in range(0,len(value),72)) if wrap else value


def decode_markers(payload):
    if payload[:2]!=b'\x01\x01': raise SyncError('Unsupported existing Serato marker version')
    data=b64decode(payload[2:].rstrip(b'\0'))
    if data[:2]!=b'\x01\x01': raise SyncError('Unsupported inner marker version')
    pos=2; entries=[]
    while pos<len(data) and data[pos]:
        end=data.index(b'\0',pos);kind=data[pos:end].decode('ascii');pos=end+1
        if pos+4>len(data): raise SyncError('Truncated marker length')
        size=struct.unpack_from('>I',data,pos)[0];pos+=4
        if pos+size>len(data): raise SyncError('Truncated marker data')
        entries.append((kind,data[pos:pos+size]));pos+=size
    return entries


def cue_entries(tags):
    """The cues and loops held in a file's Serato tags, from the older tag when only that one exists."""
    if tags.get('Serato Markers2'):
        return [entry for entry in decode_markers(tags['Serato Markers2']) if entry[0] in ('CUE','LOOP')]
    legacy=tags.get('Serato Markers_',b'')
    return [legacy[at:at+22] for at in range(6,len(legacy)-21,22) if legacy[at]==0]


def encode_markers(entries):
    body=b'\x01\x01'+b''.join(k.encode()+b'\0'+struct.pack('>I',len(v))+v for k,v in entries)+b'\0'
    return (b'\x01\x01'+b64encode(body)).ljust(470,b'\0')


def serato32(value):
    if not 0<=value<=0xFFFFFF: raise SyncError('Marker exceeds legacy Serato time range')
    return bytes([(value>>21)&7,(value>>14)&127,(value>>7)&127,value&127])


def legacy_markers(cues,loops,color=b'\x07\x7f\x7f\x7f'):
    out=b'\x02\x05'+struct.pack('>I',14)
    for i in range(14):
        cue=cues.get(i) if i<5 else (loops[i-5] if i-5<len(loops) else None)
        start=b'\0'+serato32(cue.start) if cue else b'\x7f'*5
        end=b'\0'+serato32(cue.end) if cue and i>=5 else b'\x7f'*5
        rgb=int.from_bytes(bytes(cue.color),'big') if cue else 0
        out+=start+end+b'\0'+b'\x7f'*5+serato32(rgb)+bytes([1 if i<5 else 3,0])
    return out+color


def beatgrid(beats):
    if not beats: return None
    if any(not isinstance(b,(list,tuple)) or len(b)!=3 for b in beats):
        raise SyncError('Invalid source beat grid')
    if any(type(t) not in (int,float) or type(bpm) not in (int,float) for t,_,bpm in beats):
        raise SyncError('Invalid source beat grid')
    if any(not math.isfinite(t) or not math.isfinite(bpm) or t<0 or bpm<=0 for t,_,bpm in beats):
        raise SyncError('Invalid source beat grid')
    if any(beats[i][0]>=beats[i+1][0] for i in range(len(beats)-1)): raise SyncError('Nonmonotonic source beat grid')
    if any(type(meter) is not int or not 1<=meter<=4 or meter!=(beats[0][1]-1+i)%4+1
           for i,(_,meter,_) in enumerate(beats)):
        raise SyncError('Unsupported source beat grid bar phase')
    # Anchor on a downbeat; preceding pickup beats extrapolate from this anchor.
    start=next((i for i,b in enumerate(beats) if b[1]==1),None)
    if start is None: raise SyncError('Source beat grid has no verified downbeat')
    if any(bpm!=beats[start][2] or abs(t-(beats[start][0]+(i-start)*60/bpm))>.002
           for i,(t,_,bpm) in enumerate(beats[:start])):
        raise SyncError('Variable pickup beats before the first downbeat cannot be represented safely')
    anchors=[start]
    anchor=start
    for i in range(start+1,len(beats)):
        expected=beats[anchor][0]+(i-anchor)*60/beats[anchor][2]
        if beats[i][2]!=beats[anchor][2] or abs(beats[i][0]-expected)>0.002:
            anchors.append(i);anchor=i
    try:
        positions=[struct.unpack('>f',struct.pack('>f',t))[0] for t,_,_ in beats]
        terminal_bpm=struct.unpack('>f',struct.pack('>f',beats[-1][2]))[0]
    except (OverflowError,struct.error) as error:
        raise SyncError('Source grid exceeds Serato position precision') from error
    if (not terminal_bpm>0 or any(abs(position-beats[i][0])>.002 for i,position in enumerate(positions))
            or any(a>=b for a,b in zip(positions,positions[1:]))):
        raise SyncError('Source grid exceeds Serato position precision')
    anchor=anchors[-1]
    if any(abs(beats[i][0]-(positions[anchor]+(i-anchor)*60/terminal_bpm))>.002
           for i in range(anchor+1,len(beats))):
        anchors.append(len(beats)-1)
    # Endpoint interpolation can exceed the source tolerance even when both endpoints pass.
    refined=[start]
    for left,right in zip(anchors,anchors[1:]):
        step=(positions[right]-positions[left])/(right-left)
        if any(abs(beats[i][0]-(positions[left]+(i-left)*step))>.002 for i in range(left+1,right)):
            refined.extend(range(left+1,right+1))
        else: refined.append(right)
    anchors=refined
    step=((positions[anchors[1]]-positions[start])/(anchors[1]-start)
          if len(anchors)>1 else 60/terminal_bpm)
    if any(abs(beats[i][0]-(positions[start]+(i-start)*step))>.002 for i in range(start)):
        raise SyncError('Variable pickup beats before the first downbeat cannot be represented safely')
    out=b'\x01\0'+struct.pack('>I',len(anchors))
    for j,i in enumerate(anchors):
        out+=struct.pack('>f',beats[i][0])
        out+=struct.pack('>I',anchors[j+1]-i) if j+1<len(anchors) else struct.pack('>f',beats[i][2])
    return out+b'\0'


def tempo_map(first: float, bpm: float) -> bytes:
    """Serato DJ 4 tempo map for one steady tempo starting at the first downbeat."""
    return (b'\x02\x00\x00\x01' + struct.pack('>d', first) + struct.pack('>I', 1) + struct.pack('>d', 0.0)
            + struct.pack('>d', bpm) + struct.pack('>d', 0.25) + b'\x01' + b'\x00' * 8)


def _tempo_map_matches(data: bytes, grid: bytes) -> bool:
    if len(data) != len(tempo_map(0.0, 0.0)):
        return False
    first, bpm = struct.unpack_from('>d', data, 4)[0], struct.unpack_from('>d', data, 24)[0]
    if data != tempo_map(first, bpm):
        return False
    try:
        return struct.pack('>ff', first, bpm) == grid[6:14]
    except OverflowError:
        return False


def build_tags(track, old, *, lock_variable_grids=False, database_locked=False, grid_plan=None,
               losses=None) -> tuple[dict, list[str]]:
    new=dict(old); warnings=[]; lose=losses.append if losses is not None else (lambda _: None)
    cues={}; memory=[];loops=[]
    entries = (decode_markers(old['Serato Markers2']) if old.get('Serato Markers2')
               else [('COLOR', b'\0\xff\xff\xff'), ('BPMLOCK', b'\0')])
    locks = [value for kind, value in entries if kind == 'BPMLOCK']
    if locks not in ([], [b'\0'], [b'\1']):
        raise SyncError('Ambiguous Serato beatgrid lock. Existing tags preserved.')
    grid = None
    if track.grid_state == 'unsupported':
        warnings.append('Unsupported source beatgrid. Existing Serato beatgrid preserved.')
    elif track.grid:
        grid = base64.b64decode(track.grid, validate=True)
        from .grid import MAX_SOURCE_BEATS, _decode_segments
        if not _decode_segments(grid, max_segments=MAX_SOURCE_BEATS):
            raise SyncError('Invalid source beatgrid. Existing tags preserved.')
    elif track.beats:
        grid = beatgrid(track.beats)
    locked = database_locked or locks == [b'\1']
    grid_differs = bool(grid and grid != old.get('Serato BeatGrid'))
    # A single marker is a fixed grid. Never lock an unrelated grid already on disk.
    want_lock = bool(lock_variable_grids and grid and struct.unpack_from('>I',grid,2)[0] > 1
                     and not (locked and grid_differs))
    add_lock = want_lock and locks != [b'\1']
    if add_lock and old.get('Serato Markers_') and not old.get('Serato Markers2') and not track.cues:
        # An empty modern marker set would mask the legacy cues on subsequent imports.
        add_lock = False
        want_lock = False
        warnings.append('Skipped beatgrid lock to preserve legacy Serato cues. Lock the track in Serato.')
    if locked and grid_differs:
        warnings.append('Locked Serato beatgrid preserved. Unlock the track in Serato to replace its grid.')
    elif grid:
        new['Serato BeatGrid'] = grid
    tempo_differs = False
    if grid and not locked and 'Serato Tempo Map' in old:
        if struct.unpack_from('>I', grid, 2)[0] > 1:
            del new['Serato Tempo Map']
        elif not _tempo_map_matches(old['Serato Tempo Map'], grid):
            new['Serato Tempo Map'] = tempo_map(*struct.unpack_from('>ff', grid, 6))
        tempo_differs = new.get('Serato Tempo Map') != old['Serato Tempo Map']
    if add_lock:
        entries = [(kind, value) for kind, value in entries if kind != 'BPMLOCK']
        entries.append(('BPMLOCK', b'\1'))
        new['Serato Markers2'] = encode_markers(entries)
    color_rgb=effective_color_rgb(track)
    if color_rgb and not (track.cues or old.get('Serato Markers2') or not old.get('Serato Markers_')):
        lose(('color','Track color was not written to a file that has only legacy Serato cue tags'))
    if color_rgb and (track.cues or old.get('Serato Markers2') or not old.get('Serato Markers_')):
        color=b'\0'+bytes.fromhex(color_rgb)
        if ('COLOR',color) not in entries or sum(k=='COLOR' for k,_ in entries)!=1:
            entries=[('COLOR',color) if k=='COLOR' else (k,v) for k,v in entries]
            if ('COLOR',color) not in entries: entries.insert(0,('COLOR',color))
            new['Serato Markers2']=encode_markers(entries)
    for cue in sorted(track.cues,key=lambda c:(c.slot is None,c.slot if c.slot is not None else 99,c.start)):
        if cue.start<0 or cue.start>0xFFFFFF or cue.end>0xFFFFFF:
            warnings.append('Cue outside supported Serato time range');continue
        if cue.end>=0:
            if cue.end<=cue.start: warnings.append('Invalid loop skipped');continue
            if len(loops)<8: loops.append(cue)
            else: warnings.append('Saved loop capacity exceeded (8)')
            if cue.active: warnings.append('Active loop converted to a saved loop; '
                                                'automatic activation is not transferred')
            if cue.slot is not None: warnings.append('Hot loop converted to a saved loop')
        elif cue.slot is None: memory.append(cue)
        elif 0<=cue.slot<8 and cue.slot not in cues: cues[cue.slot]=cue
        else:
            warnings.append('Hot cue capacity exceeded (8), or duplicate pad')
            lose(('hot_cues','Serato has 8 hot cues; extra hot cues were not written'))
    for cue in memory:
        if any(c.start==cue.start for c in cues.values()):
            lose(('memory_cues','Memory cue merged into the hot cue at the same position'));continue
        slot=next((i for i in range(8) if i not in cues),None)
        if slot is None:
            warnings.append('Memory cue exceeds remaining hot cue capacity')
            lose(('memory_cues','No free hot cue slot for a memory cue'))
        else: cues[slot]=cue;warnings.append('Memory cue mapped to an unused hot cue slot')
    if track.cues:
        entries=[e for e in entries if e[0] not in ('CUE','LOOP')]
        for slot,c in sorted(cues.items()):
            label=c.label.replace('\0','').encode('utf-8')[:50].decode('utf-8','ignore').encode()+b'\0'
            entries.append(('CUE',bytes([0,slot])+struct.pack('>I',c.start)+b'\0'+bytes(c.color)+b'\0\0'+label))
        for slot,c in enumerate(loops):
            label=c.label.replace('\0','').encode('utf-8')[:1000].decode('utf-8','ignore').encode()+b'\0'
            entries.append(('LOOP',bytes([0,slot])+struct.pack('>II',c.start,c.end)+b'\xff'*4
                            +b'\0'+bytes(c.color)+b'\0\0'+label))
        new['Serato Markers2']=encode_markers(entries)
        oldlegacy=old.get('Serato Markers_',b'')
        color=oldlegacy[-4:] if len(oldlegacy)==318 else b'\x07\x7f\x7f\x7f'
        new['Serato Markers_']=legacy_markers(cues,loops,color)
    if grid_plan is not None:
        grid_plan.update(grid_updates=int(tempo_differs or (grid_differs and not locked)),
                         grid_locks=int(add_lock or (want_lock and not database_locked)),
                         lock_asset=want_lock and not database_locked,
                         locked_grids_skipped=int(grid_differs and locked), preserve_bpm=locked)
    return new,sorted(set(warnings))


def _audio(path):
    ext=Path(getattr(path,'name',path)).suffix.lower()
    if hasattr(path,'seek'):path.seek(0)
    if ext=='.mp3':
        try: return ID3(path,translate=False), 'id3'
        except ID3NoHeaderError: return ID3(), 'id3'
    classes={'.wav':WAVE,'.wave':WAVE,'.aif':AIFF,'.aiff':AIFF,'.flac':FLAC,'.m4a':MP4,'.mp4':MP4}
    if ext not in classes: raise SyncError(f'Unsupported tag format: {ext}')
    a=classes[ext](path,translate=False) if ext in ('.wav','.wave','.aif','.aiff') else classes[ext](path)
    return a, 'flac' if ext=='.flac' else 'mp4' if ext in ('.m4a','.mp4') else 'chunk'


def _unwrap(value,name):
    raw=b64decode(value)
    prefix=b'application/octet-stream\0\0'+name.encode()+b'\0'
    if not raw.startswith(prefix): raise SyncError(f'Unrecognized existing {name} wrapper')
    return raw[len(prefix):]


def read_tags(path) -> dict[str, bytes]:
    a,kind=_audio(path); tags=a if kind=='id3' else a.tags
    if tags is None: return {}
    result={}
    for name in NAMES:
        if kind in ('id3','chunk'):
            frame=tags.get('GEOB:'+name)
            if frame: result[name]=bytes(frame.data)
        elif name in FLAC_NAMES:
            key=FLAC_NAMES[name] if kind=='flac' else '----:com.serato.dj:'+MP4_NAMES[name]
            values=tags.get(key,[])
            if len(values)>1: raise SyncError('Multiple Serato tag values require manual review')
            if values:
                value=values[0].encode() if isinstance(values[0],str) else bytes(values[0])
                result[name]=_unwrap(value,name)
    return result


def _write_tags(path, values):
    a,kind=_audio(path)
    if kind!='id3' and a.tags is None: a.add_tags()
    tags=a if kind=='id3' else a.tags
    for name in NAMES:
        if kind in ('id3','chunk'):
            tags.delall('GEOB:'+name)
            if name in values:
                tags.add(GEOB(encoding=0,mime='application/octet-stream',filename='',desc=name,data=values[name]))
        elif name in FLAC_NAMES:
            key=FLAC_NAMES[name] if kind=='flac' else '----:com.serato.dj:'+MP4_NAMES[name]
            if key in tags: del tags[key]
            if name in values:
                wrapped=b'application/octet-stream\0\0'+name.encode()+b'\0'+values[name]
                data=b64encode(wrapped,kind=='flac' or name!='Serato BeatGrid')
                tags[key]=[data.decode()] if kind=='flac' else [MP4FreeForm(data,dataformat=AtomDataType.UTF8)]
    if hasattr(path,'seek'):path.seek(0)
    if kind=='id3':
        version=a.version[1] if a.version[1] in (3,4) else 4
        a.save(path,v2_version=version)
    elif kind=='chunk': a.save(path,v2_version=tags.version[1] if tags.version[1] in (3,4) else 4)
    else: a.save(path)
    if read_tags(path)!=values: raise SyncError(f'Tag verification failed: {path}')


NOT_ALLOWED = ("Cloud9Music isn't allowed to change this song: {}. In Finder, check Sharing & Permissions for the song "
               'and its folder')


class SongChanged(SyncError):
    pass


def song_copy(song, name):
    """The temporary copy beside a song. Dropbox ignores files whose names start with ".~"."""
    return song.with_name(f'.~c9-{name}{song.suffix}')


def write_problem(path):
    """What stops write_tags from replacing this song, and the first step to fix it. None when nothing does."""
    song = Path(path).resolve()
    try:
        for kind, item in (('song', song), ('folder', song.parent)):
            if getattr(item.stat(), 'st_flags', 0) & (stat.UF_IMMUTABLE | stat.SF_IMMUTABLE):
                return f'This {kind} is locked: {item}. In Finder, choose File > Get Info and turn off Locked'
    except OSError:
        return NOT_ALLOWED.format(path)
    if (os.access(song, READ_OK | WRITE_OK | DELETE_OK | READ_DETAILS_OK)
            and os.access(song.parent, READ_OK | WRITE_OK)):
        return None
    return NOT_ALLOWED.format(path)


def write_tags(path, values, expected_stamp=None, *, copy=None, before_replace=lambda: None):
    """Write the tags to a copy, then put the copy in the song's place, so a crash can't damage the song.

    The song keeps its Finder tags, access list and creation date. Hard links to it keep the old tags.
    """
    song = Path(path).resolve()
    copy = copy or song_copy(song, uuid4().hex)
    info = song.stat() if song.exists() else None
    expected = expected_stamp or (info and stat_stamp(info))
    if info is None or stat_stamp(info) != expected:
        raise SongChanged(f'This song changed before its cues were written: {path}.')
    if cloud_only(info):
        raise SyncError(f'This song is in the cloud, not on this Mac: {path}. Download it to this Mac, then try again.')
    if problem := write_problem(song):
        raise SyncError(f'{problem}, then try again.')
    try:
        discard_copy(copy)
        clone_file(song, copy)
        with open(copy, 'r+b') as handle:
            _write_tags(handle, values)
            handle.flush()
            os.fsync(handle.fileno())
        before_replace()
        if file_stamp(song) != expected:
            raise SongChanged(f'This song changed while its cues were being written: {path}.')
        durable_replace(copy, song)
    except (OSError, MutagenError) as error:
        if isinstance(error, PermissionError) or getattr(error, 'errno', None) == errno.EROFS:
            raise SyncError(f'{NOT_ALLOWED.format(path)}, then try again.') from error
        plain = plain_error(error, song)
        if plain is error:
            raise
        raise plain from error
    finally:
        discard_copy(copy)


def restore_tags(path, original, expected_stamp=None, **options):
    write_tags(path, original, expected_stamp, **options)
