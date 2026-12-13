import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch,MagicMock
from app_core.tiny_remote import RemoteBridge
class RemoteTests(unittest.TestCase):
 def bridge(self):
  self.sessions=SimpleNamespace(_active=None);state=SimpleNamespace(store=SimpleNamespace(get_setting=lambda key,default=None:default),sessions=self.sessions,tiny=lambda:SimpleNamespace(state=lambda:{'cast':{},'kino':{}}))
  self.soap=Mock(return_value='<x/>');self.command=Mock(return_value=(True,None));self.status=Mock(return_value={'tv':{'connected':True,'volume':18}})
  return RemoteBridge(lambda:state,self.status,lambda:{'position':20,'minimum':0,'maximum':100,'base':10},self.soap,self.command)
 def test_state_preserves_tiny_contract_and_caches_tv_poll(self):
  b=self.bridge();self.assertEqual(b.state()['volume'],18);self.assertTrue(b.state()['connected']);self.assertEqual(self.status.call_count,1)
 def test_volume_is_absolute_validated(self):
  b=self.bridge();b.command('volume',{'v':28});self.command.assert_called_with(volume=28)
  with self.assertRaises(ValueError):b.command('volume',{'v':float('nan')})
 def test_navigation_allowlist(self):
  b=self.bridge();b.command('key',{'key':'KEY_OK'});self.command.assert_called_once_with('KEY_OK');self.assertIn('error',b.command('key',{'key':'shell'}))
 def test_seek_keeps_relative_stream_time(self):
  b=self.bridge();b.command('cast/seek',{'t':40});self.soap.assert_any_call('Seek','<Unit>REL_TIME</Unit><Target>00:00:30</Target>')
 def test_offline_power_not_sent_blindly(self):
  b=self.bridge();self.assertIn('error',b.command('power',{}));self.command.assert_not_called()
 def test_wake_packet_is_direct_and_does_not_toggle_online_tv(self):
  b=self.bridge();udp=MagicMock();udp.__enter__.return_value=udp
  env={'MINIS_TV_IP':'10.2.3.4','MINIS_TV_WAKE_MAC':'00:11:22:33:44:55','MINIS_TV_WAKE_BROADCAST':'10.2.3.255'}
  with patch.dict('os.environ',env),patch('app_core.tiny_remote.socket.create_connection',side_effect=OSError),patch('app_core.tiny_remote.socket.socket',return_value=udp):
   self.status.return_value={'tv':{'connected':False}};r=b.command('power',{});self.assertTrue(r['wake']['sent']);self.assertFalse(r['wake']['online']);self.assertEqual(udp.sendto.call_count,4)
   packet=udp.sendto.call_args_list[0].args[0];self.assertEqual(len(packet),102);self.assertEqual(packet[:6],bytes([255])*6)
  with patch.dict('os.environ',env),patch('app_core.tiny_remote.socket.create_connection',return_value=MagicMock()),patch('app_core.tiny_remote.socket.socket') as socket:
   r=b.command('power',{});self.assertTrue(r['wake']['online']);socket.assert_not_called();self.command.assert_not_called()
 def test_real_tv_position_and_pause_override_stale_local_state(self):
  b=self.bridge()
  def soap(action,**kwargs):
   if action=='GetTransportInfo':return '<x><CurrentTransportState>PAUSED_PLAYBACK</CurrentTransportState></x>'
   return '<x><TrackURI>http://tv.example/movie</TrackURI><RelTime>00:02:12</RelTime><TrackDuration>00:42:00</TrackDuration><TrackMetaData>&lt;DIDL-Lite&gt;&lt;title&gt;Actual show&lt;/title&gt;&lt;/DIDL-Lite&gt;</TrackMetaData></x>'
  self.soap.side_effect=soap;s=b.state();self.assertEqual(s['cast']['position'],132);self.assertFalse(s['cast']['playing']);self.assertEqual(s['cast']['title'],'Actual show');self.assertEqual(s['cast']['target'],'tv')
if __name__=='__main__':unittest.main()
