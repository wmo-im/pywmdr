##############################################################################
#
# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.
#
###############################################################################

import json
import logging
import re
import uuid

from jsonschema import FormatChecker
from jsonschema.validators import Draft202012Validator
from pywis_topics.topics import TopicHierarchy


from pywmdr.bundle import WMDR2_FILES
from pywmdr.codelists import WMDSCodelists
from pywmdr.errors import TestSuiteError
from pywmdr.util import (get_current_datetime_rfc3339, get_package_version,
                         get_userdir, yaml_load)

LOGGER = logging.getLogger(__name__)

WSI_REGEX = re.compile('^(0|1|2|3)-([1-9]\\d*)-([0-9]+)-([A-Za-z0-9\\._-]+)$')


def gen_test_id(test_id: str) -> str:
    """
    Convenience function to print test identifier as URI

    :param test_id: test suite identifier

    :returns: test identifier as URI
    """

    return f'http://wigos.wmo.int/spec/wmdr/2/conf/core/{test_id}'


class WMDR2TestSuite:
    def __init__(self, record):
        """
        initializer

        :param data: dict of WMDR2 JSON

        :returns: `pywmdr.wmdr2.ets.WMDR2TestSuite`
        """

        self.version = get_package_version()
        self.errors = []
        self.codelists = WMDSCodelists()
        self.record = record
        self.relax_centre_id_checks = False
        self.th = TopicHierarchy(tables=get_userdir())

    def run_tests(self, relax_centre_id_checks=False):

        results = []
        tests = []

        self.relax_centre_id_checks = relax_centre_id_checks

        ets_report = {
            'id': str(uuid.uuid4()),
            'report_type': 'ets',
            'summary': {
                'PASSED': 0,
                'FAILED': 0,
                'SKIPPED': 0,
                'WARNINGS': 0
            },
            'generated_by': f'pywmdr {self.version} (https://github.com/wmo-im/pywmdr)'  # noqa
        }

        for f in dir(WMDR2TestSuite):
            if all([callable(getattr(WMDR2TestSuite, f)),
                    f.startswith('test_requirement'),
                    not f.endswith('validation')]):
                tests.append(f)

        LOGGER.debug('Running schema validation')
        result = self.test_requirement_validation()
        results.append(result)
        if result['code'] == 'FAILED':
            self.errors.append(result)

        for t in tests:
            result = getattr(self, t)()
            results.append(result)
            if result['code'] == 'FAILED':
                self.errors.append(result)

        for code in ['PASSED', 'FAILED', 'SKIPPED', 'WARNINGS']:
            r = len([t for t in results if t['code'] == code])
            ets_report['summary'][code] = r

        ets_report['tests'] = results
        ets_report['datetime'] = get_current_datetime_rfc3339()
        ets_report['metadata_id'] = self.record['id']

        return ets_report

    def test_requirement_validation(self):
        """
        Validate that an WMDR2 record is valid to the authoritative schema.
        """

        validation_errors = []

        format_checkers = ['date-time', 'email', 'regex',
                           'uri', 'uri-reference']

        status = {
            'id': gen_test_id('validation'),
            'code': 'PASSED'
        }

        schema = WMDR2_FILES / 'wmdr2-bundled.json'

        if not schema.exists():
            msg = "WMDR2 schema missing. Run 'pywmdr bundle sync' to cache"
            LOGGER.error(msg)
            raise RuntimeError(msg)

        with schema.open() as fh:
            LOGGER.debug(f'Validating {self.record} against {schema}')
            validator = Draft202012Validator(
                json.load(fh),
                format_checker=FormatChecker(formats=format_checkers)
            )

            for error in validator.iter_errors(self.record):
                LOGGER.debug(f'{error.json_path}: {error.message}')
                validation_errors.append(f'{error.json_path}: {error.message}')

            if validation_errors:
                status['code'] = 'FAILED'
                status['message'] = f'{len(validation_errors)} error(s)'
                status['errors'] = validation_errors

        return status

    def test_requirement_codelisted_values(self):
        """
        Test property values against required codelists
        """

        validation_errors = []

        status = {
            'id': gen_test_id('codelisted-values'),
            'code': 'PASSED'
        }

        codelisted_values = []

        LOGGER.debug('Validating against codelisted values')

        codelisted_values.append(
            ('facilityType', [self.record['properties'].get('facilityType')]))

        codelisted_values.append(
            ('wmoRegion', [self.record['properties'].get('wmoRegion')]))

        for territory in self.record['properties'].get('territories', []):
            codelisted_values.append(('territory', [territory['territory']]))

        for observation in self.record['properties']['observations']:
            codelisted_values.append(
                ('observedGeometry', [observation.get('observedGeometry')]))
            codelisted_values.append(
                ('observedProperty', [observation['observedProperty']]))

            for program_affiliation in observation.get('programAffiliations'):
                codelisted_values.append(
                    ('programAffiliation', [program_affiliation['programAffiliation']]))  # noqa
                codelisted_values.append(
                    ('reportingStatus', [program_affiliation.get('reportingStatus')]))  # noqa

            for configuration in observation['configurations']:
                codelisted_values.append(
                    ('observingMethod', [configuration.get('observingMethod')]))  # noqa
                codelisted_values.append(
                    ('operatingStatus', [configuration.get('operatingStatus')]))  # noqa
                codelisted_values.append(
                    ('sourceOfObservation', [configuration.get('sourceOfObservation')]))  # noqa

                vertical_distance = configuration.get('verticalDistance')

                if vertical_distance is not None:
                    codelisted_values.append(
                        ('unit', [vertical_distance['unit']]))
                    codelisted_values.append(
                        ('referenceSurface', [vertical_distance['referenceSurface']]))  # noqa

        for codelisted_value in codelisted_values:
            LOGGER.debug(f'Testing {codelisted_value[0]} against {codelisted_value[1]}')  # noqa
            for codelisted_value2 in codelisted_value[1]:
                if not self.codelists.is_valid(codelisted_value[0], codelisted_value2):  # noqa
                    msg = f'Invalid codelist value for {codelisted_value[0]}'
                    validation_errors.append(msg)

        if validation_errors:
            status['code'] = 'FAILED'
            status['message'] = f'{len(validation_errors)} error(s)'
            status['errors'] = validation_errors

        return status

    def test_requirement_identifier(self):
        """
        Validate that a WMDR record has a valid identifier.
        """

        status = {
            'id': gen_test_id('identifier'),
            'code': 'PASSED'
        }

        identifier = self.record['id']

        identifier_tokens = identifier.split(':', 4)
        if len(identifier_tokens) < 5:
            status['code'] = 'FAILED'
            status['message'] = 'identifier does not have at least five tokens'
            return status

        if not identifier.startswith('urn:wmo:md:'):
            status['code'] = 'FAILED'
            status['message'] = 'bad prefix'
            return status

        if ' ' in identifier_tokens[-1]:
            status['code'] = 'FAILED'
            status['message'] = 'spaces in local identifier'
            return status

        centre_id = identifier_tokens[3]

        if centre_id.endswith('-test'):
            LOGGER.debug('Test centre-id, no further centre-id testing')
        else:
            if centre_id not in self.th.topics[3]:
                status['code'] = 'FAILED'
                status['message'] = f'Invalid centre-id: {centre_id}'

                if self.relax_centre_id_checks:
                    status['code'] = 'WARNING'

                return status

        if not identifier.isascii():
            status['code'] = 'FAILED'
            status['message'] = 'Invalid characters in id'
            return status

        LOGGER.debug('Validating WSI format')

        local_identifier = identifier_tokens[-1]

        if local_identifier in ['', None]:
            status['code'] = 'FAILED'
            status['message'] = 'Empty / null local identifier'
            return status

        match = re.search(WSI_REGEX, local_identifier)
        if match is None:
            status['code'] = 'FAILED'
            status['message'] = 'Invalid WSI'
            return status

        LOGGER.debug('Validating WSI allocation')

        centre_id_wsi_allocation = get_userdir() / 'wmdr2' / 'wigos_nodes_wsi.yml'  # noqa

        if not centre_id_wsi_allocation.exists():
            msg = "centre-id to WSI allocation lookup missing. Run 'pywmdr bundle sync' to cache"  # noqa
            LOGGER.error(msg)
            raise RuntimeError(msg)

        with centre_id_wsi_allocation.open() as fh:
            centre_id_wsi_allocation_lookup = yaml_load(fh)
            if not centre_id.endswith('-test'):
                is_wsi_allocation_valid = False
                if centre_id not in centre_id_wsi_allocation_lookup:
                    status['code'] = 'FAILED'
                    status['message'] = 'centre-id not found for WSI allocation validation'  # noqa
                    return status

                accepts = centre_id_wsi_allocation_lookup[centre_id]['wsi-patterns'].get('accept', [])  # noqa
                rejects = centre_id_wsi_allocation_lookup[centre_id]['wsi-patterns'].get('reject', [])  # noqa

                for reject in rejects:
                    if re.search(reject, local_identifier) is not None:
                        status['code'] = 'FAILED'
                        status['message'] = 'Rejected WSI allocation'
                        return status

                for accept in accepts:
                    if re.search(accept, local_identifier) is not None:
                        is_wsi_allocation_valid = True
                        break

                if not is_wsi_allocation_valid:
                    status['code'] = 'FAILED'
                    status['message'] = 'Invalid WSI allocation'
                    return status

        return status

    def test_requirement_conformance(self):
        """
        Validate that a WCMP record provides valid conformance information.
        """

        status = {
            'id': gen_test_id('conformance'),
            'code': 'PASSED',
            'message': 'Passes given schema is compliant/valid'
        }

        return status

    def raise_for_status(self):
        """
        Raise error if one or more failures were found during validation.

        :returns: `pywmdr.errors.TestSuiteError` or `None`
        """

        if len(self.errors) > 0:
            raise TestSuiteError('Invalid WMDR2 record', self.errors)
