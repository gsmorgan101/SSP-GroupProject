from multiprocessing import freeze_support

from ssp_project.pipeline import main


if __name__ == "__main__":
    freeze_support()
    main()
