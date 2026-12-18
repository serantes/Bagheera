import glob
import os
import subprocess
import sys
import tomllib
from setuptools import find_namespace_packages, setup
from setuptools.dist import Distribution
from setuptools.command.install import install
from setuptools.command.develop import develop
from setuptools.command.build_ext import build_ext
from setuptools.command.build_py import build_py

try:
    from setuptools.command.bdist_wheel import bdist_wheel as _bdist_wheel
except ImportError:  # older setuptools
    from wheel.bdist_wheel import bdist_wheel as _bdist_wheel


def compile_wrapper():
    base_path = os.path.abspath(os.path.dirname(__file__))

    # Source path requested
    source_file = os.path.join(
        base_path, 'src', 'bagheerasearch', 'tools', 'baloo_wrapper', 'baloo_wrapper.cpp'
    )

    # Destination path requested (inside core/bagheera_search_lib/)
    output_dir = os.path.join(base_path, 'src', 'bagheerasearch', 'core', 'search_lib')
    output_lib = os.path.join(output_dir, 'libbaloo_wrapper.so')

    # Create destination directory if it doesn't exist
    os.makedirs(output_dir, exist_ok=True)

    if not os.path.exists(source_file):
        print(f"✘ Error: Source file not found at {source_file}")
        sys.exit(1)

    packages = ['KF6Baloo', 'KF6BalooEngine', 'KF6FileMetadata', 'KF6CoreAddons', 'Qt6Core']
    cflags = []
    libs = []

    for pkg in packages:
        try:
            cf = subprocess.check_output(['pkg-config', '--cflags', pkg], text=True).split()
            lb = subprocess.check_output(['pkg-config', '--libs', pkg], text=True).split()
            cflags.extend(cf)
            libs.extend(lb)
        except subprocess.CalledProcessError:
            print(f"  [!] Warning: pkg-config could not find {pkg}")

    extra_includes = [
        '-I/usr/include/KF6',
        '-I/usr/include/KF6/KFileMetaData',
        '-I/usr/include/qt6',
        '-I/usr/include/qt6/QtCore'
    ]

    # Remove duplicates while preserving order (link order can matter)
    cflags = list(dict.fromkeys(cflags + extra_includes))
    libs = list(dict.fromkeys(libs))

    compile_cmd = [
        'g++', '-shared', '-o', output_lib,
        '-fPIC', '-std=c++17', '-O2',
        source_file
    ] + cflags + libs

    try:
        print(f"Executing compilation:\n{' '.join(compile_cmd)}")
        subprocess.check_call(compile_cmd)
    except subprocess.CalledProcessError:
        print("\n✘ Compilation failed.")
        sys.exit(1)


def compile_translations():
    """Compile po/<lang>/<domain>.po into src/<domain>/locale (KDE layout).

    Each catalog becomes src/<domain>/locale/<lang>/LC_MESSAGES/<domain>.mo,
    which is shipped as package data and found by the i18n modules.
    """
    base_path = os.path.abspath(os.path.dirname(__file__))
    po_dir = os.path.join(base_path, 'po')
    if not os.path.isdir(po_dir):
        return
    for lang in sorted(os.listdir(po_dir)):
        lang_dir = os.path.join(po_dir, lang)
        if not os.path.isdir(lang_dir):
            continue
        for po_name in sorted(os.listdir(lang_dir)):
            if not po_name.endswith('.po'):
                continue
            domain = po_name[:-3]
            out_dir = os.path.join(base_path, 'src', domain, 'locale', lang, 'LC_MESSAGES')
            os.makedirs(out_dir, exist_ok=True)
            cmd = ['msgfmt', '--check', '-o', os.path.join(out_dir, domain + '.mo'),
                   os.path.join(lang_dir, po_name)]
            try:
                subprocess.check_call(cmd)
            except (OSError, subprocess.CalledProcessError) as e:
                print(f"✘ Error compiling translations ({' '.join(cmd)}): {e}")
                sys.exit(1)


class CustomInstall(install):
    def run(self):
        compile_wrapper()
        compile_translations()
        super().run()


class CustomDevelop(develop):
    def run(self):
        compile_wrapper()
        compile_translations()
        super().run()


class CustomBuildExt(build_ext):
    def run(self):
        compile_wrapper()
        super().run()


class CustomBuildPy(build_py):
    def run(self):
        compile_wrapper()
        compile_translations()
        super().run()


class BinaryDistribution(Distribution):
    """Declare that the distribution ships a compiled binary (libbaloo_wrapper.so).

    This makes setuptools treat the package as platform-specific, so *all*
    of it (modules and metadata) goes into platlib (lib64 on openSUSE)
    instead of being split between lib and lib64.
    """

    def has_ext_modules(self):
        return True


class CustomBdistWheel(_bdist_wheel):
    """Tag the wheel as py3-none-<platform>.

    The .so is not a CPython extension, so it does not depend on the
    Python version, only on the platform.
    """

    def get_tag(self):
        _, _, plat = super().get_tag()
        return 'py3', 'none', plat


SRC_DIR = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'src')
DOC_DIR = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'doc')
# Where bagheerainfo.gui.help looks for the manuals (<data dir>/bagheera/doc).
MANUAL_TARGET = 'share/bagheera/doc'
COMPONENTS_ENV = 'BAGHEERA_COMPONENTS'


def selected_components():
    """Return the components to install, with those they require.

    They are read from BAGHEERA_COMPONENTS, a list separated by commas or
    spaces; when it is unset or empty, every component is installed.

    Returns:
        tuple: The components, and their names, or None when all of them
        are installed by default.
    """
    base_path = os.path.abspath(os.path.dirname(__file__))
    with open(os.path.join(base_path, 'pyproject.toml'), 'rb') as f:
        components = tomllib.load(f)['tool']['bagheera']['components']

    requested = os.environ.get(COMPONENTS_ENV, '').replace(',', ' ').split()
    unknown = sorted(set(requested) - set(components))
    if unknown:
        sys.exit(f"✘ Error: unknown {COMPONENTS_ENV} components: {', '.join(unknown)}"
                 f" (available: {', '.join(components)})")

    if not requested:
        return list(components.values()), None
    pending, chosen = list(requested), []
    while pending:
        name = pending.pop(0)
        if name not in chosen:
            chosen.append(name)
            pending.extend(components[name].get('requires', []))
    # Keep the order of pyproject.toml, so the metadata does not depend on
    # the order of the variable.
    chosen = [name for name in components if name in chosen]
    return [components[name] for name in chosen], chosen


def manual_files(manual):
    """Return the files of the user manual of a component.

    Args:
        manual (dict): ``name``, the application in the names of the
            Markdown files, and ``pictures``, the prefix of its pictures.

    Returns:
        list: The paths, relative to the source tree, of the manual in each
        language and of its pictures.
    """
    name = glob.escape(manual['name'])
    patterns = [f'Bagheera {name} User Manual (*).md',
                f'Manual de uso de Bagheera {name} (*).md',
                f"{glob.escape(manual['pictures'])} - *.png"]
    return sorted(
        os.path.relpath(path, os.path.dirname(DOC_DIR))
        for pattern in patterns
        for path in glob.glob(os.path.join(glob.escape(DOC_DIR), pattern)))


def component_options():
    """Return the setup() options of the selected components."""
    packages, requires, scripts, data_files = [], [], [], {}
    components, names = selected_components()
    for component in components:
        for package in component.get('packages', []):
            packages.append(package)
            packages.extend(
                f'{package}.{sub}'
                for sub in find_namespace_packages(
                    os.path.join(SRC_DIR, package)))
        requires.extend(component.get('dependencies', []))
        scripts.extend(f'{name} = {target}'
                       for name, target in component.get('scripts', {}).items())
        for target, files in component.get('data-files', {}).items():
            data_files.setdefault(target, []).extend(files)
        if 'manual' in component:
            data_files.setdefault(MANUAL_TARGET, []).extend(
                manual_files(component['manual']))
    options = {}
    if names:
        # A build folder of their own: the default one may hold the
        # packages of the other components, which would be installed too.
        options['build'] = {'build_base': os.path.join('build', '-'.join(names))}
    return {
        'options': options,
        'packages': packages,
        'install_requires': list(dict.fromkeys(requires)),
        'entry_points': {'console_scripts': scripts},
        'data_files': list(data_files.items()),
    }


# The rest is read from pyproject.toml
setup(
    distclass=BinaryDistribution,
    cmdclass={
        'install': CustomInstall,
        'develop': CustomDevelop,
        'build_ext': CustomBuildExt,
        'build_py': CustomBuildPy,
        'bdist_wheel': CustomBdistWheel,
    },
    **component_options(),
)
