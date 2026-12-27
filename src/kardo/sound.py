"""Volume, and whatever is playing in any app or browser tab."""

import asyncio

from kardo.problem import Cant


def _speakers():
    from pycaw.pycaw import AudioUtilities

    return AudioUtilities.GetSpeakers().EndpointVolume


def volume() -> int:
    return round(_speakers().GetMasterVolumeLevelScalar() * 100)


def set_volume(percent: int) -> int:
    percent = max(0, min(100, percent))
    _speakers().SetMasterVolumeLevelScalar(percent / 100, None)
    return percent


def mute(on: bool) -> None:
    _speakers().SetMute(on, None)


def media(what: str) -> bool:
    """what: play, pause, skip_next or skip_previous. False when nothing is open that can play."""

    async def go() -> bool | None:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as Manager,
        )

        session = (await Manager.request_async()).get_current_session()
        return await getattr(session, f"try_{what}_async")() if session else None

    done = asyncio.run(go())
    if done is False:
        raise Cant("The player refused that.")
    return bool(done)
