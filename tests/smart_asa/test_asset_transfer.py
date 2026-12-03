import functools

import pytest
from algokit_utils import (
    AlgoAmount,
    AlgorandClient,
    AssetTransferParams,
    LogicError,
    SigningAccount,
)
from algosdk.constants import ZERO_ADDRESS

import smart_contracts.errors as err
from smart_contracts.artifacts.smart_asa.smart_asa_client import SmartAsaClient
from tests.conftest import SmartASAConfig
from tests.support import (
    DEFAULT_FROZEN,
    account_freeze,
    add_transfer,
    balance,
    circulating_supply,
    claw_back_and_redeem,
    global_freeze,
    transfer,
)

# Protocol error of a transfer from or to an account not holding the Controlled ASA
ASA_MISSING = "missing from"


class TestIssue:
    def test_pass_as_reserve(
        self,
        min_fee_2x: AlgoAmount,
        reserve: SigningAccount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        receiver: SigningAccount,
    ) -> None:
        assert circulating_supply(smart_asa_client, smart_asa_id) == 0
        assert balance(smart_asa_client, smart_asa_id, receiver) == 0

        transfer(
            smart_asa_client,
            smart_asa_id,
            signer=reserve,
            asset_sender=smart_asa_client.app_address,
            asset_receiver=receiver.address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        )
        assert circulating_supply(smart_asa_client, smart_asa_id) == asa_config.total
        assert balance(smart_asa_client, smart_asa_id, receiver) == asa_config.total

    def test_pass_as_reserve_and_clawback(
        self,
        min_fee_2x: AlgoAmount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        reserve_and_clawback: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        assert circulating_supply(smart_asa_client, smart_asa_id) == 0
        assert balance(smart_asa_client, smart_asa_id, receiver) == 0

        transfer(
            smart_asa_client,
            smart_asa_id,
            signer=reserve_and_clawback,
            asset_sender=smart_asa_client.app_address,
            asset_receiver=receiver.address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        )
        assert circulating_supply(smart_asa_client, smart_asa_id) == asa_config.total
        assert balance(smart_asa_client, smart_asa_id, receiver) == asa_config.total

    @DEFAULT_FROZEN
    def test_fail_into_frozen_account_as_reserve_and_clawback(
        self,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        reserve_and_clawback: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        # Roles compose: issuing follows the Reserve rules, even for the Clawback
        with pytest.raises(LogicError, match=err.RECEIVER_FROZEN):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve_and_clawback,
                asset_sender=smart_asa_client.app_address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    @DEFAULT_FROZEN
    def test_pass_into_frozen_account_as_reserve_and_clawback(
        self,
        min_fee_2x: AlgoAmount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        reserve_and_clawback: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        # Issue to itself as Reserve, then move to the frozen account as Clawback
        group = add_transfer(
            smart_asa_client.new_group(),
            smart_asa_id,
            signer=reserve_and_clawback,
            asset_sender=smart_asa_client.app_address,
            asset_receiver=reserve_and_clawback.address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        )
        add_transfer(
            group,
            smart_asa_id,
            signer=reserve_and_clawback,
            asset_sender=reserve_and_clawback.address,
            asset_receiver=receiver.address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        ).send()
        assert balance(smart_asa_client, smart_asa_id, receiver) == asa_config.total

    def test_fail_frozen_reserve(
        self,
        reserve: SigningAccount,
        freeze: SigningAccount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        receiver: SigningAccount,
    ) -> None:
        account_freeze(smart_asa_client, smart_asa_id, freeze, reserve.address)
        with pytest.raises(LogicError, match=err.RESERVE_FROZEN):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve,
                asset_sender=smart_asa_client.app_address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    def test_fail_frozen_reserve_and_clawback(
        self,
        freeze: SigningAccount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        reserve_and_clawback: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        account_freeze(
            smart_asa_client, smart_asa_id, freeze, reserve_and_clawback.address
        )
        with pytest.raises(LogicError, match=err.RESERVE_FROZEN):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve_and_clawback,
                asset_sender=smart_asa_client.app_address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    def test_fail_unauthorized(
        self,
        eve: SigningAccount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        receiver: SigningAccount,
    ) -> None:
        with pytest.raises(LogicError, match=err.UNAUTHORIZED_RESERVE):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=eve,
                asset_sender=smart_asa_client.app_address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    def test_fail_as_clawback(
        self,
        clawback: SigningAccount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        receiver: SigningAccount,
    ) -> None:
        with pytest.raises(LogicError, match=err.UNAUTHORIZED_RESERVE):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=clawback,
                asset_sender=smart_asa_client.app_address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    def test_fail_global_frozen(
        self,
        reserve: SigningAccount,
        freeze: SigningAccount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        receiver: SigningAccount,
    ) -> None:
        global_freeze(smart_asa_client, smart_asa_id, freeze)
        with pytest.raises(LogicError, match=err.GLOBAL_FROZEN):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve,
                asset_sender=smart_asa_client.app_address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    @DEFAULT_FROZEN
    def test_fail_frozen_receiver(
        self,
        reserve: SigningAccount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        receiver: SigningAccount,
    ) -> None:
        with pytest.raises(LogicError, match=err.RECEIVER_FROZEN):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve,
                asset_sender=smart_asa_client.app_address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    def test_fail_self_issuing(
        self,
        reserve: SigningAccount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
    ) -> None:
        with pytest.raises(LogicError, match=err.SELF_ISSUE):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve,
                asset_sender=smart_asa_client.app_address,
                asset_receiver=smart_asa_client.app_address,
                asset_amount=1,
            )

    def test_fail_over_issuing(
        self,
        reserve: SigningAccount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        receiver: SigningAccount,
    ) -> None:
        with pytest.raises(LogicError, match=err.OVER_ISSUE):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve,
                asset_sender=smart_asa_client.app_address,
                asset_receiver=receiver.address,
                asset_amount=asa_config.total + 1,
            )

    def test_fail_over_issuing_max_amount(
        self,
        min_fee_2x: AlgoAmount,
        reserve: SigningAccount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        receiver: SigningAccount,
    ) -> None:
        # With units already issued, the max amount fails with the error, not an overflow
        issue = functools.partial(
            transfer,
            smart_asa_client,
            smart_asa_id,
            signer=reserve,
            asset_sender=smart_asa_client.app_address,
            asset_receiver=receiver.address,
        )
        issue(asset_amount=1, fee=min_fee_2x)
        with pytest.raises(LogicError, match=err.OVER_ISSUE):
            issue(asset_amount=2**64 - 1)


class TestRedeem:
    def test_pass_as_reserve(
        self,
        min_fee_2x: AlgoAmount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        reserve_with_supply: SigningAccount,
    ) -> None:
        assert circulating_supply(smart_asa_client, smart_asa_id) == asa_config.total
        assert (
            balance(smart_asa_client, smart_asa_id, reserve_with_supply)
            == asa_config.total
        )

        transfer(
            smart_asa_client,
            smart_asa_id,
            signer=reserve_with_supply,
            asset_sender=reserve_with_supply.address,
            asset_receiver=smart_asa_client.app_address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        )
        assert circulating_supply(smart_asa_client, smart_asa_id) == 0
        assert balance(smart_asa_client, smart_asa_id, reserve_with_supply) == 0

    def test_fail_holder_units_as_reserve_and_clawback(
        self,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        reserve_and_clawback: SigningAccount,
        account_with_supply: SigningAccount,
    ) -> None:
        # Roles compose: redeeming follows the Reserve rules, even for the Clawback
        with pytest.raises(LogicError, match=err.CLAWBACK_REDEEM):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve_and_clawback,
                asset_sender=account_with_supply.address,
                asset_receiver=smart_asa_client.app_address,
                asset_amount=1,
            )

    def test_pass_holder_units_as_reserve_and_clawback(
        self,
        min_fee_2x: AlgoAmount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        freeze: SigningAccount,
        reserve_and_clawback: SigningAccount,
        account_with_supply: SigningAccount,
    ) -> None:
        # Forced redemption of a frozen holder: claw back, then redeem, in one group
        account_freeze(
            smart_asa_client, smart_asa_id, freeze, account_with_supply.address
        )
        claw_back_and_redeem(
            smart_asa_client,
            smart_asa_id,
            signer=reserve_and_clawback,
            holder=account_with_supply.address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        )
        assert circulating_supply(smart_asa_client, smart_asa_id) == 0
        assert balance(smart_asa_client, smart_asa_id, account_with_supply) == 0

    def test_fail_unauthorized(
        self,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        account_with_supply: SigningAccount,
    ) -> None:
        with pytest.raises(LogicError, match=err.UNAUTHORIZED_RESERVE):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=account_with_supply,
                asset_sender=account_with_supply.address,
                asset_receiver=smart_asa_client.app_address,
                asset_amount=1,
            )

    def test_fail_as_clawback(
        self,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        clawback: SigningAccount,
        account_with_supply: SigningAccount,
    ) -> None:
        with pytest.raises(LogicError, match=err.UNAUTHORIZED_RESERVE):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=clawback,
                asset_sender=account_with_supply.address,
                asset_receiver=smart_asa_client.app_address,
                asset_amount=1,
            )

    def test_fail_global_frozen(
        self,
        freeze: SigningAccount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        reserve_with_supply: SigningAccount,
    ) -> None:
        global_freeze(smart_asa_client, smart_asa_id, freeze)
        with pytest.raises(LogicError, match=err.GLOBAL_FROZEN):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve_with_supply,
                asset_sender=reserve_with_supply.address,
                asset_receiver=smart_asa_client.app_address,
                asset_amount=1,
            )

    def test_fail_frozen_reserve(
        self,
        freeze: SigningAccount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        reserve_with_supply: SigningAccount,
    ) -> None:
        account_freeze(
            smart_asa_client, smart_asa_id, freeze, reserve_with_supply.address
        )
        with pytest.raises(LogicError, match=err.RESERVE_FROZEN):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve_with_supply,
                asset_sender=reserve_with_supply.address,
                asset_receiver=smart_asa_client.app_address,
                asset_amount=1,
            )

    def test_fail_clawback_redeem(
        self,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        reserve: SigningAccount,
        account_with_supply: SigningAccount,
    ) -> None:
        with pytest.raises(LogicError, match=err.CLAWBACK_REDEEM):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=reserve,
                asset_sender=account_with_supply.address,
                asset_receiver=smart_asa_client.app_address,
                asset_amount=1,
            )


class TestClawback:
    def test_pass(
        self,
        min_fee_2x: AlgoAmount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        clawback: SigningAccount,
        account_with_supply: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        assert (
            balance(smart_asa_client, smart_asa_id, account_with_supply)
            == asa_config.total
        )
        assert balance(smart_asa_client, smart_asa_id, receiver) == 0

        transfer(
            smart_asa_client,
            smart_asa_id,
            signer=clawback,
            asset_sender=account_with_supply.address,
            asset_receiver=receiver.address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        )
        assert balance(smart_asa_client, smart_asa_id, account_with_supply) == 0
        assert balance(smart_asa_client, smart_asa_id, receiver) == asa_config.total

    def test_pass_global_frozen(
        self,
        min_fee_2x: AlgoAmount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        clawback: SigningAccount,
        freeze: SigningAccount,
        account_with_supply: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        global_freeze(smart_asa_client, smart_asa_id, freeze)
        transfer(
            smart_asa_client,
            smart_asa_id,
            signer=clawback,
            asset_sender=account_with_supply.address,
            asset_receiver=receiver.address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        )
        assert balance(smart_asa_client, smart_asa_id, receiver) == asa_config.total

    def test_pass_frozen_accounts(
        self,
        min_fee_2x: AlgoAmount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        clawback: SigningAccount,
        freeze: SigningAccount,
        account_with_supply: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        account_freeze(
            smart_asa_client, smart_asa_id, freeze, account_with_supply.address
        )
        account_freeze(smart_asa_client, smart_asa_id, freeze, receiver.address)
        transfer(
            smart_asa_client,
            smart_asa_id,
            signer=clawback,
            asset_sender=account_with_supply.address,
            asset_receiver=receiver.address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        )
        assert balance(smart_asa_client, smart_asa_id, receiver) == asa_config.total

    def test_fail_unauthorized(
        self,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        eve: SigningAccount,
        account_with_supply: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        with pytest.raises(LogicError, match=err.UNAUTHORIZED_CLAWBACK):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=eve,
                asset_sender=account_with_supply.address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    @pytest.mark.parametrize("asset_amount", [0, 1])
    def test_fail_zero_asset_sender(
        self,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        clawback: SigningAccount,
        receiver: SigningAccount,
        asset_amount: int,
    ) -> None:
        # A zero sender would make the App the sender of the Controlled ASA transfer:
        # an issue by the Clawback, skipping every Reserve check
        with pytest.raises(LogicError, match=err.ZERO_ASSET_SENDER):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=clawback,
                asset_sender=ZERO_ADDRESS,
                asset_receiver=receiver.address,
                asset_amount=asset_amount,
            )


class TestClawbackReceiver:
    def test_fail_receiver_without_asa(
        self,
        min_fee_2x: AlgoAmount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        clawback: SigningAccount,
        account_with_supply: SigningAccount,
        eve: SigningAccount,
    ) -> None:
        # The receiver must hold the Controlled ASA (protocol)
        with pytest.raises(LogicError, match=ASA_MISSING):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=clawback,
                asset_sender=account_with_supply.address,
                asset_receiver=eve.address,
                asset_amount=1,
                fee=min_fee_2x,
            )


class TestRegularTransfer:
    def test_pass_transfer(
        self,
        min_fee_2x: AlgoAmount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        account_with_supply: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        assert (
            balance(smart_asa_client, smart_asa_id, account_with_supply)
            == asa_config.total
        )
        assert balance(smart_asa_client, smart_asa_id, receiver) == 0

        transfer(
            smart_asa_client,
            smart_asa_id,
            signer=account_with_supply,
            asset_sender=account_with_supply.address,
            asset_receiver=receiver.address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        )
        assert balance(smart_asa_client, smart_asa_id, account_with_supply) == 0
        assert balance(smart_asa_client, smart_asa_id, receiver) == asa_config.total

    def test_fail_missing_ctrl_asa(
        self,
        smart_asa_client_no_asset: SmartAsaClient,
        eve: SigningAccount,
        dummy_asa: int,
    ) -> None:
        with pytest.raises(LogicError, match=err.MISSING_CTRL_ASA):
            transfer(
                smart_asa_client_no_asset,
                dummy_asa,
                signer=eve,
                asset_sender=eve.address,
                asset_receiver=eve.address,
                asset_amount=0,
            )

    def test_fail_invalid_ctrl_asa(
        self,
        smart_asa_client: SmartAsaClient,
        account_with_supply: SigningAccount,
        receiver: SigningAccount,
        dummy_asa: int,
    ) -> None:
        with pytest.raises(LogicError, match=err.INVALID_CTRL_ASA):
            transfer(
                smart_asa_client,
                dummy_asa,
                signer=account_with_supply,
                asset_sender=account_with_supply.address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    def test_fail_global_frozen(
        self,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        freeze: SigningAccount,
        account_with_supply: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        global_freeze(smart_asa_client, smart_asa_id, freeze)
        with pytest.raises(LogicError, match=err.GLOBAL_FROZEN):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=account_with_supply,
                asset_sender=account_with_supply.address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    def test_fail_frozen_sender(
        self,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        freeze: SigningAccount,
        account_with_supply: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        account_freeze(
            smart_asa_client, smart_asa_id, freeze, account_with_supply.address
        )
        with pytest.raises(LogicError, match=err.SENDER_FROZEN):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=account_with_supply,
                asset_sender=account_with_supply.address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    def test_fail_frozen_receiver(
        self,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        freeze: SigningAccount,
        account_with_supply: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        account_freeze(smart_asa_client, smart_asa_id, freeze, receiver.address)
        with pytest.raises(LogicError, match=err.RECEIVER_FROZEN):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=account_with_supply,
                asset_sender=account_with_supply.address,
                asset_receiver=receiver.address,
                asset_amount=1,
            )

    def test_pass_leave(
        self,
        algorand: AlgorandClient,
        min_fee_2x: AlgoAmount,
        asa_config: SmartASAConfig,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        account_with_supply: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        # Move the whole balance, then close the Controlled ASA holding, in one group
        group = add_transfer(
            smart_asa_client.new_group(),
            smart_asa_id,
            signer=account_with_supply,
            asset_sender=account_with_supply.address,
            asset_receiver=receiver.address,
            asset_amount=asa_config.total,
            fee=min_fee_2x,
        )
        group.add_transaction(
            algorand.create_transaction.asset_transfer(
                AssetTransferParams(
                    sender=account_with_supply.address,
                    asset_id=smart_asa_id,
                    receiver=smart_asa_client.app_address,
                    amount=0,
                    close_asset_to=smart_asa_client.app_address,
                )
            ),
            signer=account_with_supply.signer,
        )
        group.send()
        assert balance(smart_asa_client, smart_asa_id, receiver) == asa_config.total
        assert (
            smart_asa_id
            not in algorand.account.get_information(account_with_supply.address).assets
        )

    def test_pass_zero_between_non_holders(
        self,
        min_fee_2x: AlgoAmount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        eve: SigningAccount,
        creator: SigningAccount,
    ) -> None:
        # As for native ASA, a 0-unit transfer needs no holding (freezes still apply)
        transfer(
            smart_asa_client,
            smart_asa_id,
            signer=eve,
            asset_sender=eve.address,
            asset_receiver=creator.address,
            asset_amount=0,
            fee=min_fee_2x,
        )

    def test_fail_sender_without_asa(
        self,
        min_fee_2x: AlgoAmount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        eve: SigningAccount,
        receiver: SigningAccount,
    ) -> None:
        with pytest.raises(LogicError, match=ASA_MISSING):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=eve,
                asset_sender=eve.address,
                asset_receiver=receiver.address,
                asset_amount=1,
                fee=min_fee_2x,
            )

    def test_fail_receiver_without_asa(
        self,
        min_fee_2x: AlgoAmount,
        smart_asa_client: SmartAsaClient,
        smart_asa_id: int,
        account_with_supply: SigningAccount,
        eve: SigningAccount,
    ) -> None:
        with pytest.raises(LogicError, match=ASA_MISSING):
            transfer(
                smart_asa_client,
                smart_asa_id,
                signer=account_with_supply,
                asset_sender=account_with_supply.address,
                asset_receiver=eve.address,
                asset_amount=1,
                fee=min_fee_2x,
            )
