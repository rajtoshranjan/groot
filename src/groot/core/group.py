"""This device among the user's devices: everything between them, in one place.

What each part does is in its own module. With one device they exist and do nothing.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from groot.core.devices import Devices, DevicesView
from groot.core.lost import Lost
from groot.core.master import Master
from groot.core.restarts import Restarts
from groot.core.signins import SignIns
from groot.core.sync import Sync


@dataclass(frozen=True)
class Group:
    devices: Devices
    sync: Sync
    master: Master
    sign_ins: SignIns
    restarts: Restarts
    # Ends the sign-ins that a lost device has too.
    end_sign_ins: Callable[[], Awaitable[Lost]]
    # What this device can't do for long without the others, as a sentence.
    borrowed: Callable[[], str]

    async def start(self) -> None:
        await self.sync.start()
        await self.devices.start()
        await self.master.start()

    async def close(self) -> None:
        await self.restarts.close()
        await self.master.close()
        await self.sync.close()
        await self.devices.close()

    def busy(self) -> bool:
        """Whether anything goes on between the devices that a restart would cut off."""
        return self.master.busy() or self.sync.joining or self.devices.inviting

    async def listing(self) -> DevicesView:
        view = self.devices.listing()
        holder = self.master.holder
        return view.model_copy(
            update={
                "devices": [
                    device.model_copy(
                        update={
                            "master": device.here == holder,
                            "problem": self.sync.problem(device.id),
                        }
                    )
                    for device in view.devices
                ],
                "borrowed": self.borrowed(),
                "has_data": len(view.devices) == 1 and await self.sync.has_data(),
            }
        )

    async def remove(self, device: str, *, lost: bool) -> Lost:
        """Takes a device off the list. A `lost` one keeps what it has, so the sign-ins it
        has end, and what only the user can end is named."""
        known = next((other for other in self.devices.others() if other.id == device), None)
        await self.devices.remove(device)
        if not lost:
            return Lost()
        left = await self.end_sign_ins()
        if known is not None:
            # Those it has to itself were never shared: no other device can end them, or
            # knows whether there are any.
            left.change.append(f"sign-ins made for {known.name} alone, if there are any")
        return left
