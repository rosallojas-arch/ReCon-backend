from django.db import models
from bins.models import Bin


class Deposit(models.Model):
    class DepositStatus(models.TextChoices):
        VALID = 'VALID', 'Valid'
        INVALID = 'INVALID', 'Invalid'
        TOO_LIGHT = 'TOO_LIGHT', 'Too Light'

    deposit_code = models.CharField(
        max_length=50,
        unique=True
    )

    bin = models.ForeignKey(
        Bin,
        on_delete=models.PROTECT,
        related_name='deposits'
    )

    weight_grams = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0
    )

    status = models.CharField(
        max_length=20,
        choices=DepositStatus.choices
    )

    minutes_earned = models.PositiveIntegerField(
        default=0
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return self.deposit_code


class GuestReservation(models.Model):
    bin = models.ForeignKey(Bin, on_delete=models.CASCADE)
    guest_digest = models.CharField(max_length=64, db_index=True)
    started_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    active = models.BooleanField(default=True)
    deposit = models.OneToOneField(
        Deposit, null=True, blank=True, on_delete=models.PROTECT
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["bin"],
                condition=models.Q(active=True),
                name="one_active_guest_per_bin",
            ),
        ]
