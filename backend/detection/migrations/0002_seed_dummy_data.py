from django.db import migrations


def seed_dummy_data(apps, schema_editor):
    Stakeholder = apps.get_model("detection", "Stakeholder")
    Region = apps.get_model("detection", "Region")

    stakeholder_rows = [
        ("AgriFreight Logistics", "LOGISTICS"),
        ("Red Cross Zone B", "NGO"),
        ("Forest Relief Unit 3", "NGO"),
        ("RapidAid NGO West", "NGO"),
        ("Civic Rescue Network", "NGO"),
        ("GujLogix Transport", "LOGISTICS"),
    ]

    stakeholder_map = {}
    for name, stakeholder_type in stakeholder_rows:
        stakeholder, _ = Stakeholder.objects.get_or_create(
            name=name,
            defaults={"stakeholder_type": stakeholder_type},
        )
        stakeholder_map[name] = stakeholder

    region_rows = [
        (
            "Surendranagar Corridor",
            22.7276,
            71.6489,
            ["AgriFreight Logistics", "Red Cross Zone B"],
        ),
        (
            "Gir Foothill Response Belt",
            21.1240,
            70.8240,
            ["Forest Relief Unit 3", "RapidAid NGO West"],
        ),
        (
            "Ahmedabad Perimeter Grid",
            23.0225,
            72.5714,
            ["Civic Rescue Network", "GujLogix Transport"],
        ),
    ]

    for name, latitude, longitude, stakeholder_names in region_rows:
        region, _ = Region.objects.get_or_create(
            name=name,
            defaults={"latitude": latitude, "longitude": longitude},
        )
        region.stakeholders.set([stakeholder_map[item] for item in stakeholder_names])


def unseed_dummy_data(apps, schema_editor):
    Stakeholder = apps.get_model("detection", "Stakeholder")
    Region = apps.get_model("detection", "Region")

    region_names = [
        "Surendranagar Corridor",
        "Gir Foothill Response Belt",
        "Ahmedabad Perimeter Grid",
    ]
    stakeholder_names = [
        "AgriFreight Logistics",
        "Red Cross Zone B",
        "Forest Relief Unit 3",
        "RapidAid NGO West",
        "Civic Rescue Network",
        "GujLogix Transport",
    ]

    Region.objects.filter(name__in=region_names).delete()
    Stakeholder.objects.filter(name__in=stakeholder_names).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("detection", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_dummy_data, unseed_dummy_data),
    ]
