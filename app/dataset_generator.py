
import pandas as pd

from app.classifier import classify_aqi


def generate_scenarios():

    scenarios = []

    # Different AQI levels, including category boundaries
    aqi_values = [
        0, 25, 50, 51, 75, 100,
        101, 125, 150, 151, 175, 200,
        201, 250, 300, 301, 350, 500
    ]

    # Different temperature conditions
    temperatures = [
        12, 18, 22, 26, 30, 34, 36, 40, 42
    ]

    # Different UV conditions
    uv_values = [0, 1, 3, 5, 7, 9, 11]

    # Generate 90 regular environmental scenarios
    for i in range(90):

        aqi = aqi_values[i % len(aqi_values)]
        temperature = temperatures[(i * 3) % len(temperatures)]
        uv = uv_values[(i * 2) % len(uv_values)]

        scenarios.append({
            "scenario_id": f"S{i + 16:03d}",
            "scenario_description": "Combined environmental conditions",
            "data_type": "synthetic",
            "us_aqi": aqi,
            "temperature_2m": temperature,
            "uv_index": uv,
            "expected_aqi_category": classify_aqi(aqi)
        })

    # Generate 5 scenarios with missing AQI
    for i in range(5):

        scenarios.append({
            "scenario_id": f"S{i + 106:03d}",
            "scenario_description": "Missing air quality reading",
            "data_type": "synthetic",
            "us_aqi": None,
            "temperature_2m": 25 + i,
            "uv_index": 3 + i,
            "expected_aqi_category": "Unknown"
        })

    # Generate 5 scenarios with missing temperature
    test_aqi = [35, 85, 125, 175, 250]

    for i in range(5):

        aqi = test_aqi[i]

        scenarios.append({
            "scenario_id": f"S{i + 111:03d}",
            "scenario_description": "Missing temperature reading",
            "data_type": "synthetic",
            "us_aqi": aqi,
            "temperature_2m": None,
            "uv_index": 4,
            "expected_aqi_category": classify_aqi(aqi)
        })

    # Generate 5 scenarios with missing UV
    test_aqi = [50, 100, 150, 200, 300]

    for i in range(5):

        aqi = test_aqi[i]

        scenarios.append({
            "scenario_id": f"S{i + 116:03d}",
            "scenario_description": "Missing UV reading",
            "data_type": "synthetic",
            "us_aqi": aqi,
            "temperature_2m": 30,
            "uv_index": None,
            "expected_aqi_category": classify_aqi(aqi)
        })

    # Load the original 15 scenarios
    original = pd.read_csv(
        "data/raw/environment_scenarios.csv"
    )

    # Convert original dataset into a combined dataset
    additional = pd.DataFrame(scenarios)

    combined = pd.concat(
        [original, additional],
        ignore_index=True
    )

    # Save the expanded dataset separately
    combined.to_csv(
        "data/raw/environment_scenarios_full.csv",
        index=False
    )

    print("DATASET GENERATION SUCCESSFUL")
    print("TOTAL SCENARIOS:", len(combined))
    print("ORIGINAL SCENARIOS:", len(original))
    print("NEW SCENARIOS:", len(additional))


if __name__ == "__main__":
    generate_scenarios()
