"""Print, as JSON, each enabled repository that offers a package and whether
dnf checks package signatures from it.

Usage: repo_gpgcheck.py NAME [REPO_ID ...]
REPO_ID entries are enabled for the query, as dnf --enablerepo would.
"""

import json
import sys


def query_dnf5(name, enable):
    import libdnf5

    base = libdnf5.base.Base()
    base.load_config()
    base.setup()
    sack = base.get_repo_sack()
    sack.create_repos_from_system_configuration()
    for pattern in enable:
        repos = libdnf5.repo.RepoQuery(base)
        repos.filter_id(pattern, libdnf5.common.QueryCmp_GLOB)
        for repo in repos:
            repo.enable()
    sack.load_repos(libdnf5.repo.Repo.Type_AVAILABLE)

    packages = libdnf5.rpm.PackageQuery(base)
    packages.filter_name([name])
    packages.filter_available()
    result = {}
    for package in packages:
        repo = package.get_repo()
        config = repo.get_config()
        # dnf5 5.2 renamed gpgcheck to pkg_gpgcheck.
        option = getattr(config, "get_pkg_gpgcheck_option", None) or config.get_gpgcheck_option
        result[repo.get_id()] = bool(option().get_value())
    return result


def query_dnf4(name, enable):
    import dnf
    import dnf.rpm

    base = dnf.Base()
    base.conf.read()
    base.conf.substitutions["releasever"] = dnf.rpm.detect_releasever(base.conf.installroot)
    base.conf.substitutions.update_from_etc(base.conf.installroot)
    base.read_all_repos()
    for pattern in enable:
        for repo in base.repos.get_matching(pattern):
            repo.enable()
    base.fill_sack(load_system_repo=False)
    packages = base.sack.query().available().filter(name=name)
    return {package.reponame: bool(base.repos[package.reponame].gpgcheck) for package in packages}


def main():
    name, enable = sys.argv[1], sys.argv[2:]
    try:
        result = query_dnf5(name, enable)
    except ImportError:
        result = query_dnf4(name, enable)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
