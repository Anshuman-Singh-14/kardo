"""Wi-Fi, Bluetooth and the hotspot."""

import asyncio

from kardo.problem import Cant


def switch(kind: str, on: bool) -> None:
    """kind: WI_FI or BLUETOOTH."""

    async def go() -> None:
        from winrt.windows.devices.radios import Radio, RadioAccessStatus, RadioState

        radios = [r for r in await Radio.get_radios_async() if r.kind.name == kind]
        if not radios:
            raise Cant("This PC doesn't have that.")
        for radio in radios:
            state = RadioState.ON if on else RadioState.OFF
            if await radio.set_state_async(state) != RadioAccessStatus.ALLOWED:
                raise Cant("Windows doesn't allow it. Look in Settings, Privacy, Radios.")

    asyncio.run(go())


def states() -> list[tuple[str, bool]]:
    """Whether Wi-Fi and Bluetooth are on."""
    names = {"WI_FI": "Wi-Fi", "BLUETOOTH": "Bluetooth"}

    async def go() -> list[tuple[str, bool]]:
        from winrt.windows.devices.radios import Radio, RadioState

        radios = await Radio.get_radios_async()
        return [
            (names[r.kind.name], r.state == RadioState.ON) for r in radios if r.kind.name in names
        ]

    return asyncio.run(go())


def hotspot(on: bool) -> None:
    async def go() -> None:
        from winrt.windows.networking.connectivity import NetworkInformation
        from winrt.windows.networking.networkoperators import (
            NetworkOperatorTetheringManager as Manager,
        )
        from winrt.windows.networking.networkoperators import TetheringOperationStatus

        profile = NetworkInformation.get_internet_connection_profile()
        if not profile:
            raise Cant("The hotspot needs an internet connection.")
        manager = Manager.create_from_connection_profile(profile)
        job = manager.start_tethering_async() if on else manager.stop_tethering_async()
        if (await job).status != TetheringOperationStatus.SUCCESS:
            raise Cant("Windows couldn't switch the hotspot.")

    asyncio.run(go())
