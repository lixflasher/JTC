"""Start Capture CIS using only the project's private profile."""
import sys
from cis import PERSONAL, open_capture, personal_config, verify_profile
from import_component import check_installation


def main():
    check_installation(PERSONAL)
    if sys.argv[1:]==["--check"]:
        config=personal_config()
        ini=PERSONAL.parent/"capture_profile/cdssetup/OrCAD_Capture/16.6.0/Capture.ini"
        if ini.exists():
            verify_profile(ini,config)
        print("PASS JLC_Personal_166 |",config.name)
    else:
        open_capture()


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        print("启动个人 CIS 失败",exc)
        sys.exit(1)
