# App icon

Replace `app-icon.svg` (or add a square `app-icon.png`, 1024 px or larger), then run

    python tools/app_icons.py

and rebuild the apps from fresh (`briefcase create`), since an existing build keeps its old icon.
The icons inside the app are in `src/floss_matcher/resources/icons/`.
