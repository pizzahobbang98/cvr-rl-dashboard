import pytest
from backend.identity import execution_identity, verify_identity


def test_each_comparison_version_requires_its_actual_weights_and_stack():
    versions=[{'id':key,'model_source':{'sha256':key*64},
               'execution_stack':[{'name':'base','sha256':'c'*64}]} for key in ['a','b']]
    page={'kind':'comparison','policy_versions':versions}
    for version in versions:
        document={'policy_version_id':version['id'],'model_sha256':version['model_source']['sha256'],
                  'execution_identity':execution_identity(version)}
        result=verify_identity(page,document)
        assert result['policy_version_id']==version['id']
        assert result['status']=='full_stack_verified'
        with pytest.raises(ValueError,match='SHA256'):
            verify_identity(page,{**document,'model_sha256':'d'*64})
        with pytest.raises(ValueError,match='execution_identity'):
            verify_identity(page,{**document,'execution_identity':{'fingerprint':'wrong'}})
    with pytest.raises(ValueError,match='정책 버전'):
        verify_identity(page,{'model_sha256':'a'*64})
