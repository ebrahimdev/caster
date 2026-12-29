"""TVs Caster can play on, behind one small interface.

CastDevice  - Chromecast, Google TV, TVs with Chromecast built in (via pychromecast)
DlnaDevice  - DLNA/UPnP media renderers: most Samsung, LG, Sony, Panasonic, Philips
              smart TVs, and Fire TV with a DLNA receiver app.

Both offer: connect, play, pause, resume, seek, stop, set_subs, status, and the
facts the engine needs (name, host, can_play_hevc, supports_hls).
status() returns an object with player_state (PLAYING/PAUSED/BUFFERING/IDLE),
adjusted_current_time, duration and idle_reason (FINISHED/CANCELLED/ERROR/None).
"""
import re
import socket
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

DLNA_FLAGS = "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000"


# ---------------------------------------------------------------- Chromecast

class CastDevice:
    kind = "chromecast"
    supports_hls = True
    subs_toggle = True

    def __init__(self, cast):
        self.cast = cast
        self.id = str(cast.uuid)

    @property
    def name(self):
        return self.cast.cast_info.friendly_name

    @property
    def model(self):
        return self.cast.cast_info.model_name

    @property
    def host(self):
        return self.cast.cast_info.host

    def can_play_hevc(self):
        """Newer Chromecasts decode HEVC themselves; Gen 1-3 can't."""
        model = (self.model or "").lower()
        return any(k in model for k in ("ultra", "google tv", "streamer"))

    def connect(self):
        self.cast.wait(timeout=15)

    def play(self, url, mime, title, start=0, subs_vtt=None, subs_srt=None, hls=False):
        mc = self.cast.media_controller
        extra = {"media_info": {"hlsSegmentFormat": "ts", "hlsVideoSegmentFormat": "mpeg2_ts"}} if hls else {}
        mc.play_media(url, mime, title=title, current_time=start or None, subtitles=subs_vtt, **extra)
        mc.block_until_active(timeout=30)
        if subs_vtt:
            mc.enable_subtitle(1)

    def pause(self):
        self.cast.media_controller.pause()

    def resume(self):
        self.cast.media_controller.play()

    def seek(self, seconds):
        self.cast.media_controller.seek(seconds)

    def stop(self):
        self.cast.media_controller.stop()

    def set_subs(self, on):
        mc = self.cast.media_controller
        mc.enable_subtitle(1) if on else mc.disable_subtitle()

    def status(self):
        return self.cast.media_controller.status


# ---------------------------------------------------------------- DLNA / UPnP

def _hms(seconds):
    s = max(0, int(seconds))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


def _secs(text):
    m = re.match(r"(\d+):(\d+):(\d+)(?:\.\d+)?", text or "")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else 0


class DlnaDevice:
    kind = "dlna"
    supports_hls = False      # DLNA TVs are unreliable with streaming playlists: send a file
    subs_toggle = False       # subtitles are sent with the video; most TVs toggle them on their own remote

    def __init__(self, udn, name, model, control_url, service_type):
        self.id = udn
        self._name, self._model = name, model
        self.control_url, self.service_type = control_url, service_type
        self._st = types.SimpleNamespace(player_state="IDLE", adjusted_current_time=0,
                                         duration=0, idle_reason=None)
        self._polling = False
        self._session = 0
        self._played = False
        self._paused_by_us = False

    @property
    def name(self):
        return self._name

    @property
    def model(self):
        return self._model

    @property
    def host(self):
        return urllib.parse.urlparse(self.control_url).hostname

    def can_play_hevc(self):
        return False          # unknown: be safe, send H.264

    def connect(self):
        pass

    # ---- SOAP

    def _soap(self, action, **args):
        body = "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in args.items())
        env = ('<?xml version="1.0" encoding="utf-8"?>'
               '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
               's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
               f'<u:{action} xmlns:u="{self.service_type}"><InstanceID>0</InstanceID>{body}</u:{action}>'
               "</s:Body></s:Envelope>")
        req = urllib.request.Request(self.control_url, env.encode(), {
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPAction": f'"{self.service_type}#{action}"'})
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"The TV refused {action}.") from e

    @staticmethod
    def _field(xml, name):
        m = re.search(rf"<(?:\w+:)?{name}>([^<]*)</", xml)
        return m.group(1) if m else ""

    # ---- playback

    def play(self, url, mime, title, start=0, subs_vtt=None, subs_srt=None, hls=False):
        try:
            self._soap("Stop")
        except Exception:
            pass
        subs = ""
        if subs_srt:
            subs = (f'<sec:CaptionInfoEx sec:type="srt">{escape(subs_srt)}</sec:CaptionInfoEx>'
                    f'<res protocolInfo="http-get:*:text/srt:*">{escape(subs_srt)}</res>')
        didl = ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" '
                'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" xmlns:sec="http://www.sec.co.kr/">'
                '<item id="0" parentID="-1" restricted="1">'
                f"<dc:title>{escape(title)}</dc:title><upnp:class>object.item.videoItem</upnp:class>"
                f'<res protocolInfo="http-get:*:{mime}:{DLNA_FLAGS}">{escape(url)}</res>{subs}'
                "</item></DIDL-Lite>")
        self._soap("SetAVTransportURI", CurrentURI=url, CurrentURIMetaData=didl)
        self._soap("Play", Speed=1)
        self._session += 1
        self._played = False
        self._paused_by_us = False
        self._st = types.SimpleNamespace(player_state="BUFFERING", adjusted_current_time=start,
                                         duration=0, idle_reason=None)
        if start and start > 5:
            # Most TVs only accept a seek once playback has actually begun.
            end = time.time() + 20
            while time.time() < end:
                if self._soap_state() == "PLAYING":
                    break
                time.sleep(0.5)
            try:
                self.seek(start)
            except Exception:
                pass
        self._start_polling()

    def pause(self):
        self._soap("Pause")
        self._paused_by_us = True

    def resume(self):
        self._soap("Play", Speed=1)
        self._paused_by_us = False

    def seek(self, seconds):
        self._soap("Seek", Unit="REL_TIME", Target=_hms(seconds))

    def stop(self):
        self._session += 1           # ends polling for this video
        try:
            self._soap("Stop")
        except Exception:
            pass

    def set_subs(self, on):
        pass                         # not controllable over DLNA; the TV's own remote does it

    def status(self):
        return self._st

    # ---- status polling (keeps status() instant for the UI)

    def _soap_state(self):
        try:
            return self._field(self._soap("GetTransportInfo"), "CurrentTransportState")
        except Exception:
            return ""

    def _start_polling(self):
        session = self._session
        threading.Thread(target=self._poll, args=(session,), daemon=True).start()

    def _poll(self, session):
        while session == self._session:
            state = self._soap_state()
            pos = dur = 0
            try:
                info = self._soap("GetPositionInfo")
                pos = _secs(self._field(info, "RelTime"))
                dur = _secs(self._field(info, "TrackDuration"))
            except Exception:
                pass
            if session != self._session:
                return
            if state == "PLAYING":
                self._played = True
                ps, reason = "PLAYING", None
            elif state == "PAUSED_PLAYBACK":
                ps, reason = "PAUSED", None
            elif state == "TRANSITIONING" or (state in ("STOPPED", "NO_MEDIA_PRESENT") and not self._played):
                ps, reason = "BUFFERING", None
            elif state in ("STOPPED", "NO_MEDIA_PRESENT"):
                near_end = dur and self._st.adjusted_current_time >= dur - 15
                ps, reason = "IDLE", ("FINISHED" if near_end else "CANCELLED")
            else:
                ps, reason = self._st.player_state, self._st.idle_reason
            self._st = types.SimpleNamespace(
                player_state=ps, idle_reason=reason,
                adjusted_current_time=pos if (pos or ps != "IDLE") else self._st.adjusted_current_time,
                duration=dur or self._st.duration)
            if ps == "IDLE":
                return
            time.sleep(1)


# ---------------------------------------------------------------- DLNA discovery

SEARCH_TARGETS = ("urn:schemas-upnp-org:service:AVTransport:1",
                  "urn:schemas-upnp-org:device:MediaRenderer:1")


def _describe(location):
    with urllib.request.urlopen(location, timeout=4) as r:
        root = ET.fromstring(r.read())
    for el in root.iter():
        el.tag = el.tag.split("}")[-1]
    device = root.find("device")
    if device is None:
        return None
    base = root.findtext("URLBase") or location
    for svc in root.iter("service"):
        stype = svc.findtext("serviceType") or ""
        if "AVTransport" in stype and svc.findtext("controlURL"):
            return DlnaDevice(
                udn=(device.findtext("UDN") or location).strip(),
                name=(device.findtext("friendlyName") or "TV").strip(),
                model=(device.findtext("modelName") or "").strip(),
                control_url=urllib.parse.urljoin(base, svc.findtext("controlURL").strip()),
                service_type=stype.strip())
    return None


def discover_dlna(timeout=3):
    """One SSDP search. Returns DLNA renderers found on the network."""
    found, locations = {}, set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.settimeout(0.5)
        for st in SEARCH_TARGETS:
            msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
                   f'MAN: "ssdp:discover"\r\nMX: 2\r\nST: {st}\r\n\r\n').encode()
            s.sendto(msg, ("239.255.255.250", 1900))
        end = time.time() + timeout
        while time.time() < end:
            try:
                data, _ = s.recvfrom(65507)
            except socket.timeout:
                continue
            m = re.search(rb"(?im)^location:\s*(\S+)", data)
            if m:
                locations.add(m.group(1).decode())
    except OSError:
        return []
    for loc in locations:
        try:
            dev = _describe(loc)
            if dev:
                found[dev.id] = dev
        except Exception:
            pass
    return list(found.values())
