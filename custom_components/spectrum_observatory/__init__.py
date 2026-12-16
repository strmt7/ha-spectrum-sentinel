"""Spectrum Observatory; keep the measurement parsers usable outside HA Core."""

from importlib import import_module


async def async_setup(hass, _config):
    implementation = await hass.async_add_executor_job(
        import_module, f"{__name__}.integration"
    )
    await implementation.async_register(hass)
    return True


async def async_setup_entry(hass, entry):
    from .integration import async_add_entry

    return await async_add_entry(hass, entry)


async def async_unload_entry(hass, entry):
    from .integration import async_remove_entry

    return await async_remove_entry(hass, entry)
