
import pandas as pd


def split_dataset():

    # Load the complete dataset
    df = pd.read_csv(
        "data/raw/environment_scenarios_full.csv"
    )

    # Separate development and evaluation scenarios
    development_parts = []
    evaluation_parts = []

    # Split each AQI category separately
    for category, group in df.groupby(
        "expected_aqi_category"
    ):

        # Shuffle scenarios consistently
        group = group.sample(
            frac=1,
            random_state=42
        )

        # Select approximately 20% for evaluation
        evaluation_count = round(len(group) * 0.20)

        evaluation_parts.append(
            group.iloc[:evaluation_count]
        )

        development_parts.append(
            group.iloc[evaluation_count:]
        )

    # Combine the separate groups
    development = pd.concat(
        development_parts
    ).sample(frac=1, random_state=42).reset_index(drop=True)

    evaluation = pd.concat(
        evaluation_parts
    ).sample(frac=1, random_state=42).reset_index(drop=True)

    # Save both datasets
    development.to_csv(
        "data/processed/development_scenarios.csv",
        index=False
    )

    evaluation.to_csv(
        "data/processed/evaluation_scenarios.csv",
        index=False
    )

    # Display results
    print("DATASET SPLIT SUCCESSFUL")

    print("Original scenarios:", len(df))
    print("Development scenarios:", len(development))
    print("Evaluation scenarios:", len(evaluation))

    print("\nDEVELOPMENT CATEGORY COUNTS:")
    print(development["expected_aqi_category"].value_counts())

    print("\nEVALUATION CATEGORY COUNTS:")
    print(evaluation["expected_aqi_category"].value_counts())


if __name__ == "__main__":
    split_dataset()
