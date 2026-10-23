from setuptools import setup, find_packages

setup(
    name="licentrace",
    version="0.1.0",
    description="LicenTrace — Python SDK",
    packages=find_packages(),
    python_requires=">=3.11",
    install_requires=["pydantic>=2.7"],
    extras_require={
        "remote": ["httpx>=0.27"],
        "cli": ["typer>=0.12", "rich>=13"],
    },
)
