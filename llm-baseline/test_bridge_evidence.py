import copy
from pathlib import Path
import tempfile
import unittest
from collect_bridge_evidence import Collector
from verify_bridge_evidence import address, parse_vaa, verify_wormhole, verify_across, ADAPTER, RELAYER, XPOKT, SPOKES, FILLED, ZERO

WALLET='0x'+'a'*40
SENDER='0x'+'b'*40
HASH='0x'+'c'*64
DEST='0x'+'d'*64


def decoded(name, values):
    return dict(method_call=name+'()',parameters=[dict(name=k,value=v) for k,v in values.items()])


def log(emitter,name,values):
    return dict(address=dict(hash=emitter),decoded=decoded(name,values),index=1)


def worm_fixture():
    body=b'\0'*8+(30).to_bytes(2,'big')+bytes.fromhex(SENDER[2:].zfill(64))+(7).to_bytes(8,'big')+b'\x0f'+b'\xab\xcd'
    vaa='0x'+(b'\x01'+b'\0'*5+body).hex()
    row=dict(source=dict(hash=HASH,destinationEvmChainId=1,recipient=WALLET,amountRaw='100'),
             source_transaction=dict(hash=HASH,status='ok',to=ADAPTER),
             source_event=dict(sender=SENDER,sequence='7',payload='0xabcd'))
    tx=dict(hash=DEST,status='ok',timestamp='2026-01-01T00:00:00Z',to=dict(hash=RELAYER),decoded_input=decoded('deliver',dict(encodedDeliveryVAA=vaa)))
    logs=[log(RELAYER,'Delivery',dict(sourceChain='30',sequence='7',status='0',recipientContract=ADAPTER)),
          log(XPOKT,'Transfer',{'from':ZERO,'to':WALLET,'value':'100'}),
          log(ADAPTER,'BridgedIn',dict(srcChainId='30',tokenReceiver=WALLET,amount='100'))]
    return row,dict(transaction=tx,logs=dict(items=logs))


def across_fixture():
    token='0x'+'1'*40
    source=dict(depositId='7',destinationChainId='1',inputToken=token,outputToken=token,inputAmount='100',outputAmount='99',depositor=WALLET,recipient=WALLET)
    row=dict(source=dict(hash=HASH,destinationEvmChainId=1),source_event=source,
             source_transaction=dict(hash=HASH,status='ok'),destination_hash=DEST,
             lookup=dict(depositTxHash=HASH,originChainId=8453,destinationChainId=1,depositId='7',status='filled'))
    values=[int(token,16),int(token,16),100,99,8453,0,0,0,int(WALLET,16),int(WALLET,16),0,int(WALLET,16),0,99,0]
    event=dict(address=dict(hash=SPOKES[1]),topics=[FILLED,hex(8453),hex(7),hex(0)],data='0x'+''.join(f'{v:064x}' for v in values))
    call=dict(success=True,error=None,type='call',value='99',**{'from':dict(hash=SPOKES[1]),'to':dict(hash=WALLET)})
    detail=dict(transaction=dict(hash=DEST,status='ok',timestamp='2026-01-01T00:00:00Z'),logs=dict(items=[event]),**{'internal-transactions':dict(items=[call])})
    return row,detail


class BridgeTests(unittest.TestCase):
    def test_wormhole_matches_full_message_and_mint(self):
        row,detail=worm_fixture()
        self.assertTrue(verify_wormhole(row,detail)['confirmed'])
        row['source_event']['sequence']='8'
        self.assertFalse(verify_wormhole(row,detail)['confirmed'])

    def test_equal_amount_wrong_recipient_or_failed_delivery(self):
        row,detail=worm_fixture()
        detail['logs']['items'][1]['decoded']=decoded('Transfer',{'from':ZERO,'to':SENDER,'value':'100'})
        self.assertFalse(verify_wormhole(row,detail)['confirmed'])
        row,detail=worm_fixture()
        detail['logs']['items'][0]['decoded']['parameters'][2]['value']='1'
        self.assertFalse(verify_wormhole(row,detail)['confirmed'])

    def test_wrong_payload_emitter_or_reverted_transaction(self):
        row,detail=worm_fixture();row['source_event']['payload']='0xabce'
        self.assertFalse(verify_wormhole(row,detail)['confirmed'])
        row,detail=worm_fixture();detail['transaction']['status']='error'
        self.assertFalse(verify_wormhole(row,detail)['confirmed'])
        row,detail=worm_fixture();detail['logs']['items'][0]['address']['hash']=SENDER
        self.assertFalse(verify_wormhole(row,detail)['confirmed'])

    def test_across_identity_amount_and_native_receipt(self):
        row,detail=across_fixture()
        result=verify_across(row,detail)
        self.assertTrue(result['confirmed']);self.assertTrue(result['native_transfer_verified'])
        row['source_event']['depositId']='8'
        self.assertFalse(verify_across(row,detail)['confirmed'])
        row,detail=across_fixture();row['source_event']['outputAmount']='100'
        self.assertFalse(verify_across(row,detail)['confirmed'])

    def test_across_does_not_count_delegatecall_value_as_transfer(self):
        row,detail=across_fixture()
        detail['internal-transactions']['items'][0]['type']='delegatecall'
        self.assertIs(verify_across(row,detail)['native_transfer_verified'],False)

    def test_bytes32_address_and_vaa_validation(self):
        self.assertEqual(address('0x'+WALLET[2:].zfill(64)),WALLET)
        with self.assertRaises(ValueError):address('0x'+'1'*64)
        with self.assertRaises(ValueError):parse_vaa('0x010000000001')

    def test_null_timestamp_does_not_break_receipt_log_paging(self):
        with tempfile.TemporaryDirectory() as folder:
            c=Collector(Path(folder));c.fetch=lambda _:dict(items=[dict(timestamp=None)],next_page_params=None)
            result=c.pages('https://example.invalid','0000',2)
            self.assertTrue(result['exhausted'])


if __name__=='__main__':unittest.main()
