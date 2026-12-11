import os
# optionally do not load integration init
# when using e.g. const as lib in a different project whole home assistant is loaded because it expects the setup functions in the __init__.py file. 
# To avoid loading home assistant which also crashes the event loop this opt out is placed.
if not os.environ.get('SKIPP_IMPORT_HOME_ASSISTANT'):
    # Library fixes (formerly scripts/patch_libraries.sh Fix 1-4) must be in
    # place before a gateway starts its reader thread. See library_patches.py.
    from .library_patches import apply_library_patches
    apply_library_patches()
    from .eltako_integration_init import *