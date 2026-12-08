"""Admin form for SunValley list crops: the same "Type of" checks as the secretary API (SunValleyCropSerializer)."""
from django import forms

from .models import SunValleyCrop


class SunValleyCropAdminForm(forms.ModelForm):
    class Meta:
        model = SunValleyCrop
        fields = "__all__"
        labels = {"parent": "Type of", "quantity_mode": "Counted by"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "parent" in self.fields:
            # only main crops can be chosen (a type cannot have types)
            qs = SunValleyCrop.objects.filter(parent__isnull=True).select_related("sunvalley", "crop_master", "variety")
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if self.instance.crop_master_id:  # e.g. on the crop master page: only that crop's main crops
                qs = qs.filter(crop_master_id=self.instance.crop_master_id)
            self.fields["parent"].queryset = qs.order_by("sunvalley__name", "local_name")

    def clean(self):
        data = super().clean()
        instance = self.instance
        # On the main crop's page ("Types of this crop") parent is set by the inline, not a form field.
        parent = data.get("parent") if "parent" in self.fields else (instance.parent if instance.parent_id else None)
        if parent is None:
            return data
        sunvalley = data.get("sunvalley") or (instance.sunvalley if instance.sunvalley_id else parent.sunvalley)
        master = data.get("crop_master") or (instance.crop_master if instance.crop_master_id else parent.crop_master)
        variety = data["variety"] if "variety" in data else instance.variety

        if variety is not None and variety.crop_master_id != master.id:
            self.add_error("variety", f"{variety.name} is not a {master.name} variety.")
            return data
        duplicate = SunValleyCrop.objects.filter(sunvalley=sunvalley, crop_master=master, variety=variety)
        if instance.pk:
            duplicate = duplicate.exclude(pk=instance.pk)
        if variety is not None and duplicate.exists():
            self.add_error("variety", f"{variety.name} is already on {sunvalley.name}'s list.")
            return data

        if instance.pk and parent.pk == instance.pk:
            self.add_error("parent", "A crop cannot be a type of itself.")
        elif parent.parent_id:
            self.add_error("parent", f"{parent.display_name} is itself a type of {parent.parent.display_name}. Choose the main crop.")
        elif sunvalley is not None and parent.sunvalley_id != sunvalley.id:
            self.add_error("parent", f"{parent.display_name} is on {parent.sunvalley.name}'s list, not this SunValley's.")
        elif master is not None and parent.crop_master_id != master.id:
            self.add_error("parent", f"{parent.display_name} is {parent.crop_master.name}, this crop is {master.name}.")
        elif variety is None or variety.id == parent.variety_id:
            self.add_error("variety", "A type needs its own variety (e.g. 'Nendran idiv'), so its stock stays separate.")
        elif instance.pk and instance.types.exists():
            self.add_error("parent", f"{instance.display_name} has its own types, so it cannot be a type.")
        return data
