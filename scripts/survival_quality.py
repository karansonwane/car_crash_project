    import importlib.util
    spec=importlib.util.spec_from_file_location("survival_quality",ROOT/"scripts"/"survival_quality.py")
    quality=importlib.util.module_from_spec(spec); spec.loader.exec_module(quality)
    quality.enhance(ROOT,scene)