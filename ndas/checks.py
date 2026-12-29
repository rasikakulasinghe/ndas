from django.core.checks import Error, Tags, register


@register(Tags.security, deploy=True)
def check_libmagic(app_configs, **kwargs):
    """
    Without libmagic, the content checks of uploads pass every file.

    Runs with `check --deploy` only. As a normal check it would also stop
    `migrate` and the detached backup and export commands on a server that
    works today.
    """
    try:
        import magic
        magic.Magic(mime=True).from_buffer(b'%PDF-1.4')
    except Exception as e:
        return [Error(
            f'libmagic does not work ({e}), so a renamed program passes as an image or a document.',
            hint='Install the system library: `sudo apt install libmagic1`. On shared hosting, ask the host.',
            id='ndas.E001',
        )]
    return []
