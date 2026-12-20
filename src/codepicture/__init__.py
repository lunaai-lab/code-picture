"""CodePicture: call graphs of a Python repo and of a PR's changes."""

# Every validated merge to main is released; release.yml works out the next version from
# the commits since the last v<X.Y.Z> tag and stamps it here in the build tree only, so this
# value on main can lag the latest tag. Set it above the last tag to force a version.
__version__ = "0.1.0"
