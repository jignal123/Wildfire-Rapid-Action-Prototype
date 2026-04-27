from django.db import migrations, models


def update_contacts_and_gir_seed(apps, schema_editor):
    Stakeholder = apps.get_model("detection", "Stakeholder")
    Region = apps.get_model("detection", "Region")

    ngo_1, _ = Stakeholder.objects.get_or_create(
        name="Gir Wildlife NGO 1",
        defaults={
            "stakeholder_type": "NGO",
            "email": "gajjarjignal2020@gmail.com",
            "phone_number": "+91-9876543210",
        },
    )
    ngo_2, _ = Stakeholder.objects.get_or_create(
        name="Gir Wildlife NGO 2",
        defaults={
            "stakeholder_type": "NGO",
            "email": "202500819010083@glsu.edu.in",
            "phone_number": "+91-9988776655",
        },
    )
    logistics, _ = Stakeholder.objects.get_or_create(
        name="Gir Field Logistics",
        defaults={
            "stakeholder_type": "LOGISTICS",
            "phone_number": "+91-9012345678",
        },
    )

    for stakeholder, email, phone, stakeholder_type in [
        (ngo_1, "gajjarjignal2020@gmail.com", "+91-9876543210", "NGO"),
        (ngo_2, "202500819010083@glsu.edu.in", "+91-9988776655", "NGO"),
        (logistics, "", "+91-9012345678", "LOGISTICS"),
    ]:
        updates = []
        if stakeholder.email != email:
            stakeholder.email = email
            updates.append("email")
        if stakeholder.phone_number != phone:
            stakeholder.phone_number = phone
            updates.append("phone_number")
        if stakeholder.stakeholder_type != stakeholder_type:
            stakeholder.stakeholder_type = stakeholder_type
            updates.append("stakeholder_type")
        if updates:
            stakeholder.save(update_fields=updates)

    gir_region, _ = Region.objects.get_or_create(
        name="Gir Wildlife Sanctuary",
        defaults={"latitude": 21.1240, "longitude": 70.8240},
    )
    gir_region.stakeholders.add(ngo_1, ngo_2, logistics)


def reverse_contacts_and_gir_seed(apps, schema_editor):
    Stakeholder = apps.get_model("detection", "Stakeholder")
    Region = apps.get_model("detection", "Region")

    Region.objects.filter(name="Gir Wildlife Sanctuary").delete()
    Stakeholder.objects.filter(
        name__in=["Gir Wildlife NGO 1", "Gir Wildlife NGO 2", "Gir Field Logistics"]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("detection", "0002_seed_dummy_data"),
    ]

    operations = [
        migrations.AddField(
            model_name="stakeholder",
            name="email",
            field=models.EmailField(blank=True, default="", max_length=254),
        ),
        migrations.AddField(
            model_name="stakeholder",
            name="phone_number",
            field=models.CharField(blank=True, default="", max_length=20),
        ),
        migrations.RunPython(update_contacts_and_gir_seed, reverse_contacts_and_gir_seed),
    ]
