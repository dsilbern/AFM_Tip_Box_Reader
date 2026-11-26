"""Create an openBIS test object or export a QR code for an existing object."""

import argparse
from getpass import getpass
import os
from pathlib import Path
import sys


OPENBIS_URL = "https://main.datastore.bam.de"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--collection", metavar="/SPACE/PROJECT/COLLECTION")
    mode.add_argument("--object", metavar="IDENTIFIER_OR_PERMID")
    mode.add_argument(
        "--list-bam-oe", action="store_true",
        help="List organizational unit codes from openBIS",
    )
    parser.add_argument("--type", default="SAMPLE", help="openBIS object type code")
    parser.add_argument("--property", action="append", default=[], metavar="CODE=VALUE")
    parser.add_argument("--output", type=Path, default=Path("openbis_qr.png"))
    parser.add_argument("--token", action="store_true", help="Prompt for an access token")
    args = parser.parse_args()

    properties = {}
    for assignment in args.property:
        key, separator, value = assignment.partition("=")
        if not separator or not key.strip():
            parser.error("--property requires CODE=VALUE")
        properties[key.strip().lower()] = value

    if args.collection:
        parts = args.collection.split("/")
        if len(parts) != 4 or parts[0] or not all(parts[1:]):
            parser.error("--collection requires /SPACE/PROJECT/COLLECTION")
        if args.type.upper() == "SAMPLE":
            properties.setdefault("$name", "AFM QR test")
            if not properties.get("bam_oe", "").strip():
                parser.error("SAMPLE requires --property bam_oe=CODE. Use --list-bam-oe to find the code.")

    try:
        from pybis import Openbis
        import qrcode
    except ImportError:
        parser.exit(1, "This test requires pybis and qrcode[pil].\n")

    token = os.environ.get("OPENBIS_TOKEN", "").strip()
    if args.token and not token:
        token = getpass("openBIS personal access token: ").strip()
        if not token:
            parser.error("An openBIS personal access token is required")

    if not token:
        username = input("openBIS username: ").strip()
        password = getpass("openBIS password: ")
        if not username or not password:
            parser.error("An openBIS username and password are required")

    client = None
    logged_in = False
    try:
        client = Openbis(OPENBIS_URL, verify_certificates=True)
        if token:
            client.set_token(token, save_token=False)
        else:
            client.login(username, password, save_token=False)
            logged_in = True
        if args.list_bam_oe:
            terms = client.get_vocabulary("BAM_OE").get_terms().df
            print(terms[["code", "label"]].to_string(index=False))
            return
        if args.object:
            sample = client.get_object(args.object)
        else:
            sample = client.new_object(
                type=args.type,
                space=parts[1],
                experiment=args.collection,
                props=properties,
            )
            sample.save()
        perm_id = str(sample.permId)
        identifier = sample.identifier
    except Exception as exc:
        detail = str(exc)
        for secret in (token or password, getattr(client, "token", None)):
            if secret:
                detail = detail.replace(secret, "[redacted]")
        parser.exit(1, f"openBIS request failed: {detail}\n")
    finally:
        if logged_in:
            try:
                client.logout()
            except Exception:
                print("Could not close the openBIS session.", file=sys.stderr)

    print(f"Object: {identifier}\npermId: {perm_id}", flush=True)
    try:
        qrcode.make(perm_id).save(args.output, format="PNG")
    except OSError as exc:
        parser.exit(1, f"Could not write PNG: {exc}\n")
    print(f"QR code: {args.output}")


if __name__ == "__main__":
    main()
