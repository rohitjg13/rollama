from setuptools import find_packages, setup

NAME = "ropaca_ros"

setup(
    name=NAME,
    version="0.4.5",
    packages=find_packages(exclude=["test"]),
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{NAME}"]),
        (f"share/{NAME}", ["package.xml"]),
    ],
    install_requires=["setuptools"],
    entry_points={"console_scripts": ["bridge = ropaca_ros.node:main"]},
    extras_require={"test": ["pytest"]},
    zip_safe=True,
    maintainer="The ropaca contributors",
    maintainer_email="rohitjg13@users.noreply.github.com",
    description="Connects ropaca with arms and programs that use ROS 2",
    license="Apache-2.0",
)
