# pyright: reportMissingModuleSource=false
from algopy import (
    Asset,
    Global,
    OnCompleteAction,
    StateTotals,
    TemplateVar,
    TransactionType,
    Txn,
    UInt64,
    arc4,
    gtxn,
    logged_assert,
    op,
    subroutine,
    urange,
)

from smart_contracts import errors as err
from smart_contracts.arc62_interface import Arc62Interface
from smart_contracts.arc89_smart_asa.template_vars import ARC89_APP_ID
from smart_contracts.avm_library import inner_asset_config
from smart_contracts.smart_asa import config as cfg
from smart_contracts.smart_asa.contract import SmartAsa


@subroutine
def _is_mbr_payment(txn: gtxn.Transaction) -> bool:
    return (
        txn.type == TransactionType.Payment
    )  # Payment validation on ASA Metadata Registry


@subroutine
def _is_asa_metadata_registry_call(txn: gtxn.Transaction) -> bool:
    return (
        txn.type == TransactionType.ApplicationCall
        and txn.app_id.id == TemplateVar[UInt64](ARC89_APP_ID)
        and txn.on_completion == OnCompleteAction.NoOp
    )


@subroutine
def _assert_valid_controlled_asa_reconfig(txn: gtxn.Transaction, asset: Asset) -> None:
    logged_assert(
        txn.type == TransactionType.AssetConfig
        and txn.config_asset == asset
        and txn.manager == Global.current_application_address
        and txn.reserve == Global.current_application_address
        and txn.freeze == Global.current_application_address
        and txn.clawback == Global.current_application_address,
        err.INVALID_CTRL_ASA_RBAC_RECONFIG,
    )


class Arc89SmartAsa(
    SmartAsa,
    Arc62Interface,
    state_totals=StateTotals(
        global_bytes=cfg.GLOBAL_BYTES,
        global_uints=cfg.GLOBAL_UINTS,
        local_bytes=cfg.LOCAL_BYTES,
        local_uints=cfg.LOCAL_UINTS,
    ),
):
    """
    Smart ASA (ARC-20) Reference Implementation, with ASA Metadata Registry (ARC-89) integration.
    """

    def __init__(self) -> None:
        SmartAsa.__init__(self)
        # A zero ASA Metadata Registry App ID would match App creation calls
        logged_assert(
            TemplateVar[UInt64](ARC89_APP_ID) != 0, err.MISSING_ASA_METADATA_REGISTRY
        )

    @arc4.abimethod
    def asa_metadata_registry_init(
        self, *, asset: Asset, calls: UInt64, has_mbr_payment: bool
    ) -> None:
        """
        Grant the Controlled ASA Manager role to the Smart ASA Manager, for an atomic
        interaction with the ASA Metadata Registry

        The group must continue with the declared transactions and then return all the
        Controlled ASA roles to the Smart ASA Application. No transaction of the group
        can rekey its sender before that.

        Args:
            asset: Smart ASA ID
            calls: Number of ASA Metadata Registry calls
            has_mbr_payment: Whether an MBR payment precedes the ASA Metadata Registry calls
        """
        # Preconditions
        self._assert_common_preconditions(asset)
        logged_assert(Txn.sender == self.manager_addr, err.UNAUTHORIZED_MANAGER)

        # All the transactions after the ASA Metadata Registry init must be calls
        # to the ASA Metadata Registry (with an MBR payment, if required).
        # A transaction missing from the group fails as an invalid one.
        group_index = Txn.group_index
        if has_mbr_payment:
            group_index += 1
            logged_assert(
                group_index < Global.group_size
                and _is_mbr_payment(gtxn.Transaction(group_index)),
                err.INVALID_ASA_METADATA_REGISTRY_MBR_PAYMENT,
            )
        logged_assert(
            # No overflow below: the calls are at most the transactions left
            calls < Global.group_size - group_index,
            err.INVALID_ASA_METADATA_REGISTRY_CALL,
        )
        for idx in urange(group_index + 1, group_index + 1 + calls):
            txn = gtxn.Transaction(idx)
            logged_assert(
                _is_asa_metadata_registry_call(txn),
                err.INVALID_ASA_METADATA_REGISTRY_CALL,
            )

        # The ASA Metadata Registry call group must terminate granting the Controlled
        # ASA RBAC back to the Smart ASA App.
        group_index += calls + 1
        logged_assert(
            group_index < Global.group_size, err.INVALID_CTRL_ASA_RBAC_RECONFIG
        )
        _assert_valid_controlled_asa_reconfig(gtxn.Transaction(group_index), asset)

        # No account can be rekeyed until then: an application signing for the Smart
        # ASA Manager could reconfigure the Controlled ASA from within the group.
        for idx in urange(group_index + 1):
            logged_assert(
                gtxn.Transaction(idx).rekey_to == Global.zero_address,
                err.ASA_METADATA_REGISTRY_GROUP_REKEY,
            )

        # Grant the Controlled ASA Asset Manager role to the Smart ASA Manager, limited
        # to the ASA Metadata Registry interaction.
        inner_asset_config(
            config_asset=asset,
            manager=self.manager_addr,
            reserve=Global.current_application_address,
            freeze=Global.current_application_address,
            clawback=Global.current_application_address,
        )

    def _circulating_supply(self, ctrl_asset: Asset) -> UInt64:
        # ARC-62 refinement: units held by the Reserve (e.g., a treasury) are issued,
        # but not circulating
        issued = self._issued_supply(ctrl_asset)
        reserve = self.reserve_addr
        if (
            reserve == Global.zero_address
            or reserve == Global.current_application_address
        ):
            return issued
        reserve_balance, _opted_in = op.AssetHoldingGet.asset_balance(
            reserve, ctrl_asset
        )
        return issued - reserve_balance

    @arc4.abimethod(readonly=True)
    def arc62_get_circulating_supply(self, asset_id: UInt64) -> UInt64:
        """
        Get Smart ASA circulating supply

        Args:
            asset_id: Smart ASA ID

        Returns:
            Smart ASA circulating supply
        """
        asset = Asset(asset_id)

        # Preconditions
        self._assert_common_preconditions(asset)

        # Effects
        return self._circulating_supply(asset)
