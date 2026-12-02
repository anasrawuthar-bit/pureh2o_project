import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from django.core.exceptions import ValidationError


APP_TYPES = {
    'com.corezyn.pureh2o': 'customer',
    'com.corezyn.pureh2o.admin': 'admin',
}


def read_apk_metadata(upload):
    if not upload or not upload.name.lower().endswith('.apk'):
        raise ValidationError('Choose an Android APK file.')

    executable = 'aapt.exe' if os.name == 'nt' else 'aapt'
    sdk_root = os.getenv('ANDROID_HOME') or os.getenv('ANDROID_SDK_ROOT')
    if not sdk_root and os.getenv('LOCALAPPDATA'):
        sdk_root = str(Path(os.environ['LOCALAPPDATA']) / 'Android' / 'Sdk')
    aapt = os.getenv('ANDROID_AAPT_PATH') or shutil.which('aapt')
    if not aapt and sdk_root:
        candidates = sorted((Path(sdk_root) / 'build-tools').glob(f'*/{executable}'), reverse=True)
        aapt = str(candidates[0]) if candidates else None
    if not aapt:
        raise ValidationError('APK inspection is unavailable. Configure Android Build Tools on the server.')

    try:
        with TemporaryDirectory() as directory:
            apk_path = Path(directory) / 'release.apk'
            with apk_path.open('wb') as output:
                for chunk in upload.chunks():
                    output.write(chunk)
            result = subprocess.run(
                [aapt, 'dump', 'badging', str(apk_path)],
                capture_output=True, timeout=20, check=True,
            )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValidationError('Could not read version information from this APK.') from exc
    finally:
        upload.seek(0)

    package = re.search(
        r"^package: name='([^']+)' versionCode='([0-9]+)' versionName='([^']+)'",
        result.stdout.decode('utf-8', errors='replace'),
        re.MULTILINE,
    )
    if not package or len(package[3]) > 30 or not 1 <= int(package[2]) <= 2100000000:
        raise ValidationError('The APK must contain a valid version name and version code.')
    app_type = APP_TYPES.get(package[1])
    if not app_type:
        raise ValidationError('This APK is not a Pure H2O customer or admin app.')
    return {'app_type': app_type, 'version_name': package[3], 'version_code': int(package[2])}
