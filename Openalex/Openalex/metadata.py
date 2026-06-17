# metadata.py

import json


def save_metadata(
    records,
    filepath
):
    """
    Save all metadata.
    """

    with open(
        filepath,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            records,
            f,
            indent=2,
            ensure_ascii=False
        )


def save_downloaded(
    records,
    filepath
):
    """
    Save only successful
    downloads.
    """

    downloaded = [

        r

        for r in records

        if (
            r.get(
                "download_status"
            )
            == "downloaded"
        )
    ]

    save_metadata(
        downloaded,
        filepath
    )


def save_failed(
    records,
    filepath
):
    """
    Save failed downloads.
    """

    failed = [

        r

        for r in records

        if (
            r.get(
                "download_status"
            )
            != "downloaded"
        )
    ]

    save_metadata(
        failed,
        filepath
    )


def load_metadata(
    filepath
):
    """
    Load JSON metadata.
    """

    with open(
        filepath,
        "r",
        encoding="utf-8"
    ) as f:

        return json.load(f)


def generate_statistics(
    records
):
    """
    Generate summary stats.
    """

    total = len(records)

    downloaded = len(

        [

            r

            for r in records

            if (
                r.get(
                    "download_status"
                )
                == "downloaded"
            )
        ]
    )

    failed = (
        total
        - downloaded
    )

    return {

        "total_papers":
            total,

        "downloaded":
            downloaded,

        "failed":
            failed,

        "success_rate":
            round(
                (
                    downloaded
                    / total
                )
                * 100,
                2
            )
            if total > 0
            else 0
    }
